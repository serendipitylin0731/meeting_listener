import json, sqlite3
from datetime import datetime, timezone
from decimal import Decimal
import pytest
from test_app import client,register,grant
from app import core,pay
from app.db import db
from app.catalog import PLANS,PERPETUAL_EXPIRY,LEGACY_TOKEN_UNIT as U


def freeze(monkeypatch,value):
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):return value if tz else value.replace(tzinfo=None)
    monkeypatch.setattr(core,'datetime',Clock);monkeypatch.setattr(pay,'datetime',Clock)


def purchase(c,userid,planid):
    p=PLANS[planid];oid=core.uid();cfg=pay.current_config()
    c.execute('INSERT INTO orders(id,user_id,plan,amount,status,created,plan_snapshot,payment_app_id,payment_gateway,seller_id,billing_kind) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(oid,userid,planid,p['price'],'pending',core.now(),json.dumps(p),cfg['payment_app_id'],cfg['payment_gateway'],cfg['seller_id'],p['kind']))
    trade={'out_trade_no':oid,'trade_status':'TRADE_SUCCESS','trade_no':core.uid(),'total_amount':str(Decimal(p['price'])/100),'seller_id':cfg['seller_id']}
    assert pay.apply_verified_trade(c,trade,'query')
    assert pay.apply_verified_trade(c,trade,'query')
    return oid


@pytest.fixture(autouse=True)
def merchant(monkeypatch):
    monkeypatch.setenv('ALIPAY_APP_ID','billing-test-app')
    monkeypatch.setenv('ALIPAY_SELLER_ID','2088000000000001')
    monkeypatch.setenv('ALIPAY_GATEWAY',pay.PRODUCTION_GATEWAY)


def test_subscription_first_even_when_package_expires_earlier(client,monkeypatch):
    u=register(client,'priority@example.test');grant(u,minutes=2,requests=2)
    with db() as c:
        c.execute('BEGIN IMMEDIATE');purchase(c,u,'sub_lite_1')
        usage=core.charge(c,u,'minutes',121,'跨额度来源')
        assert core.balance_breakdown(c,u)=={'subscription':{'minutes':0,'tokens':160000},'package':{'minutes':1,'tokens':2*U}}
        core.refund(c,usage);core.refund(c,usage)
        assert core.balance(c,u)['minutes']==61.5
        assert c.execute('SELECT SUM(amount) FROM usage_allocations WHERE usage_id=?',(usage,)).fetchone()[0]==60.5


def test_six_month_subscription_month_end_no_rollover_and_queued_renewal(client,monkeypatch):
    t=datetime(2028,1,31,12,tzinfo=timezone.utc);freeze(monkeypatch,t)
    u=register(client,'calendar@example.test')
    with db() as c:
        c.execute('BEGIN IMMEDIATE');first=purchase(c,u,'sub_lite_6');second=purchase(c,u,'sub_standard_1')
        a=c.execute('SELECT * FROM orders WHERE id=?',(first,)).fetchone();b=c.execute('SELECT * FROM orders WHERE id=?',(second,)).fetchone()
        assert a['subscription_end']=='2028-07-31T12:00:00+00:00'
        assert b['subscription_start']==a['subscription_end']
        assert core.balance(c,u)=={'minutes':120,'tokens':160000}
        assert c.execute('SELECT COUNT(*) FROM billing_cycles WHERE order_id=?',(second,)).fetchone()[0]==0
    freeze(monkeypatch,datetime(2028,2,29,12,tzinfo=timezone.utc))
    with db() as c:
        c.execute('BEGIN IMMEDIATE');core.refresh_cycles(c,u);core.refresh_cycles(c,u)
        assert core.balance(c,u)=={'minutes':120,'tokens':160000}
        assert c.execute('SELECT COUNT(*) FROM billing_cycles WHERE order_id=?',(first,)).fetchone()[0]==2
    freeze(monkeypatch,datetime(2028,7,31,12,tzinfo=timezone.utc))
    with db() as c:
        c.execute('BEGIN IMMEDIATE');assert core.balance(c,u)=={'minutes':360,'tokens':640000}
        assert c.execute('SELECT COUNT(*) FROM billing_cycles WHERE order_id=?',(second,)).fetchone()[0]==1
    freeze(monkeypatch,datetime(2028,8,31,12,tzinfo=timezone.utc))
    with db() as c:assert core.balance(c,u)=={'minutes':0,'tokens':0}


def test_permanent_package_survives_subscription_expiry_and_billing_shows_buckets(client,monkeypatch):
    u=register(client,'forever@example.test')
    with db() as c:
        c.execute('BEGIN IMMEDIATE');oid=purchase(c,u,'pack_small');purchase(c,u,'sub_lite_1')
    b=client.get('/api/billing').json()
    assert b['balance_breakdown']=={'subscription':{'minutes':120,'tokens':160000},'package':{'minutes':60,'tokens':80000}}
    ent=next(x for x in b['entitlements'] if x['order_id']==oid)
    assert ent['permanent']==1 and ent['expires'] is None and ent['active']
    freeze(monkeypatch,datetime(2099,1,1,tzinfo=timezone.utc))
    with db() as c:assert core.balance(c,u)=={'minutes':60,'tokens':80000}


def test_schema_upgrade_preserves_existing_subscription_and_makes_legacy_packs_permanent(monkeypatch,tmp_path):
    from app import db as database
    p=tmp_path/'legacy.sqlite3';monkeypatch.setattr(database,'DB',p)
    c=sqlite3.connect(p)
    c.executescript("""
    CREATE TABLE users(id TEXT PRIMARY KEY,email TEXT UNIQUE NOT NULL,password TEXT NOT NULL,name TEXT NOT NULL,created TEXT NOT NULL);
    CREATE TABLE orders(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),plan TEXT NOT NULL,amount INTEGER NOT NULL,status TEXT NOT NULL,trade_no TEXT,created TEXT NOT NULL,paid_at TEXT);
    CREATE TABLE entitlements(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),order_id TEXT UNIQUE REFERENCES orders(id),plan TEXT NOT NULL,minutes INTEGER NOT NULL,requests INTEGER NOT NULL,expires TEXT NOT NULL,created TEXT NOT NULL);
    INSERT INTO users VALUES('u','legacy@example.test','hash','name','2026-01-01');
    INSERT INTO entitlements VALUES('pack','u',NULL,'starter',23,17,'2027-01-01','2026-01-01');
    INSERT INTO entitlements VALUES('sub','u',NULL,'year',29,13,'2026-12-01','2026-11-01');
    """);c.commit();c.close()
    database.init();database.init()
    with database.db() as c:
        a=c.execute("SELECT * FROM entitlements WHERE id='pack'").fetchone();b=c.execute("SELECT * FROM entitlements WHERE id='sub'").fetchone()
        assert (a['minutes'],a['requests'],a['permanent'],a['expires'])==(23,17,1,PERPETUAL_EXPIRY)
        assert a['tokens']==17*U
        assert b['kind']=='subscription' and b['expires']=='2026-12-01' and b['minutes']==29


def test_catalog_margins_include_half_refunds_fees_and_operating_reserve():
    # Stress estimate: all 32KB count as input tokens, 2200 output tokens, 2x for half refunds.
    ai=Decimal('0.000016');minute=Decimal(1)/30
    for key,p in PLANS.items():
        if key=='test99':continue
        months=p.get('months',1);revenue=Decimal(p['price'])/100
        cost=(minute*p['minutes']+ai*p['tokens'])*months
        reserve=(Decimal({'lite':2,'standard':3,'pro':5,'business':20,'business_plus':80}[p['tier']])*months if p['kind']=='subscription' else Decimal({'pack_small':'.5','pack_medium':'1.5','pack_large':'4','pack_business':'12'}[key]))
        margin=(revenue*Decimal('.92')-cost-reserve)/revenue
        assert margin>Decimal('.14'),(key,margin)


def test_provider_rejects_unbounded_requests_before_network():
    from app.providers import chat
    import asyncio
    with pytest.raises(ValueError):asyncio.run(chat([{'role':'user','content':'a'*32000}],2200))
    with pytest.raises(ValueError):asyncio.run(chat([{'role':'user','content':'hi'}],2201))


def test_actual_tokens_settled_once_and_unused_reservation_released(client,monkeypatch):
    from app.ai_usage import record_tokens,settle_ai
    from app import providers
    u=register(client,'token-meter@example.test');grant(u,minutes=1,requests=2)
    mid=client.post('/api/meetings',json={'title':'用量测试'}).json()['id']
    tid=client.post(f'/api/meetings/{mid}/threads',json={'title':'问答'}).json()['id']
    async def reply(*a,**k):record_tokens(120,30);return '已收到'
    monkeypatch.setattr(providers,'chat',reply)
    assert client.post(f'/api/threads/{tid}/messages',json={'text':'这场会议讨论什么？'}).status_code==200
    assert client.get('/api/me').json()['balance']['tokens']==2*U-150
    with db() as c:
        row=c.execute('SELECT * FROM usage WHERE user_id=?',(u,)).fetchone()
        assert row['kind']=='tokens' and row['amount']==150
        assert c.execute('SELECT SUM(amount) FROM usage_allocations WHERE usage_id=?',(row['id'],)).fetchone()[0]==150
        settle_ai(c,row['id'],150);assert core.balance(c,u)['tokens']==2*U-150


def test_token_failures_refund_half_reservation_and_keep_audit(client,monkeypatch):
    from app import providers
    u=register(client,'token-fail@example.test');grant(u,requests=2)
    mid=client.post('/api/meetings',json={'title':'失败测试'}).json()['id'];tid=client.post(f'/api/meetings/{mid}/threads',json={'title':'问答'}).json()['id']
    async def fail(*a,**k):raise RuntimeError('provider failed')
    monkeypatch.setattr(providers,'chat',fail)
    assert client.post(f'/api/threads/{tid}/messages',json={'text':'你好'}).status_code==502
    with db() as c:
        row=c.execute('SELECT * FROM usage WHERE user_id=?',(u,)).fetchone();assert row['amount']==U/2
        core.refund(c,row['id']);assert core.balance(c,u)['tokens']==1.5*U


def test_upgrade_value_increases_faster_than_price():
    a,b,c=[PLANS['sub_'+t+'_1'] for t in ('lite','standard','pro')]
    assert b['tokens']/a['tokens']>b['price']/a['price']
    assert c['tokens']/b['tokens']>c['price']/b['price']
    assert c['minutes']/b['minutes']>c['price']/b['price']


def test_real_provider_usage_fields_drive_token_charge(client,monkeypatch):
    import httpx
    from app import providers
    u=register(client,'reported-usage@example.test');grant(u,requests=2)
    mid=client.post('/api/meetings',json={'title':'实际用量'}).json()['id'];tid=client.post(f'/api/meetings/{mid}/threads',json={'title':'问答'}).json()['id']
    original=httpx.AsyncClient
    def response(request):return httpx.Response(200,json={'choices':[{'message':{'content':'已回复'}}],'usage':{'prompt_tokens':150,'completion_tokens':30,'total_tokens':180}})
    monkeypatch.setattr(providers.httpx,'AsyncClient',lambda **kwargs:original(transport=httpx.MockTransport(response),**kwargs))
    monkeypatch.setenv('DEEPSEEK_API','test-provider-key')
    assert client.post(f'/api/threads/{tid}/messages',json={'text':'概括这场会议'}).status_code==200
    assert client.get('/api/me').json()['balance']['tokens']==2*U-180


def test_sidebar_quota_is_scoped_and_tracks_net_use_and_expiry(client,monkeypatch):
    u=register(client,'sidebar-quota@example.test')
    with db() as c:
        purchase(c,u,'sub_lite_1');purchase(c,u,'pack_small')
        minutes=core.charge(c,u,'minutes',60,'测试转写');core.refund(c,minutes)
        core.charge(c,u,'tokens',40000,'测试 AI')
    q=client.get('/api/quota').json()
    assert q['balance']=={'minutes':150,'tokens':200000}
    assert q['remaining_percent']=={'minutes':83.3,'tokens':83.3}
    assert q['ai_remaining_percent']=={'subscription':75.0,'package':100.0}
    assert 'orders' not in q and 'usage' not in q
    billing=client.get('/api/billing').json()
    assert q=={k:billing[k] for k in q}
    freeze(monkeypatch,datetime(2099,1,1,tzinfo=timezone.utc))
    assert client.post('/api/login',json={'email':'sidebar-quota@example.test','password':'long-test-password'}).status_code==200
    assert client.get('/api/quota').json()['remaining_percent']=={'minutes':100.0,'tokens':100.0}
    register(client,'sidebar-empty@example.test')
    assert client.get('/api/quota').json()['balance']=={'minutes':0,'tokens':0}
    assert client.get('/api/quota').json()['remaining_percent']=={'minutes':0,'tokens':0}
    client.post('/api/logout')
    assert client.get('/api/quota').status_code==401


def test_android_purchase_endpoints_and_web_checkout(client, monkeypatch):
    from app import main
    user_id = register(client, 'checkout-platform@example.test')
    monkeypatch.setattr(main, 'enabled', lambda: True)
    monkeypatch.setattr(main, 'payment_url', lambda order: 'https://cashier.example.test/pay')
    plan = {'plan': 'pack_small'}
    browser = {'User-Agent': 'Mozilla/5.0 (Linux; Android 15) Chrome/140 Mobile'}
    for headers in ({'User-Agent': 'WebView EvidenceFlowAndroid/1'}, {'X-EvidenceFlow-Client': 'android'}):
        for url in ('/api/checkout/quote', '/api/orders'):
            response = client.post(url, headers=headers, json=plan)
            assert response.status_code == 403
            assert response.json()['detail'] == '请前往网页端进行订阅购买'
    with db() as c:
        assert not c.execute('SELECT 1 FROM checkout_quotes WHERE user_id=?', (user_id,)).fetchone()
        assert not c.execute('SELECT 1 FROM orders WHERE user_id=?', (user_id,)).fetchone()
    quote = client.post('/api/checkout/quote', headers=browser, json=plan)
    assert quote.status_code == 200
    order = client.post('/api/orders', headers=browser, json={**plan, 'quote_id': quote.json()['id']})
    assert order.status_code == 200
    pay_url = '/api/orders/' + order.json()['id'] + '/pay'
    assert client.post(pay_url, headers={'X-EvidenceFlow-Client': 'android'}).status_code == 403
    assert client.post(pay_url, headers=browser).status_code == 200
    assert client.get('/api/billing', headers={'X-EvidenceFlow-Client': 'android'}).json()['orders'][0]['status'] == 'pending'
