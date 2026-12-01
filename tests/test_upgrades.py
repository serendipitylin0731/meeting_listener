import json,uuid
from datetime import datetime,timezone,timedelta
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from test_app import client,register,grant
from test_billing import merchant,purchase,freeze
from app import core,pay,providers
from app.db import db
from app.catalog import PLANS,TOKENS_PER_POINT
from app.subscriptions import quote,active_period
from app.main import app

def checkout_and_pay(c,user,plan,mode='auto'):
    q=quote(c,user,user,plan,mode);oid=core.uid();cfg=pay.current_config()
    snapshot=c.execute('SELECT snapshot FROM checkout_quotes WHERE id=?',(q['id'],)).fetchone()[0]
    c.execute('INSERT INTO orders(id,user_id,plan,amount,status,created,plan_snapshot,payment_app_id,payment_gateway,seller_id,billing_kind) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(oid,user,plan,q['amount'],'pending',core.now(),snapshot,cfg['payment_app_id'],cfg['payment_gateway'],cfg['seller_id'],'subscription'))
    trade={'out_trade_no':oid,'trade_status':'TRADE_SUCCESS','trade_no':core.uid(),'total_amount':str(Decimal(q['amount'])/100),'seller_id':cfg['seller_id']}
    assert pay.apply_verified_trade(c,trade,'query');assert pay.apply_verified_trade(c,trade,'query')
    return q,oid

def test_prorated_upgrade_preserves_spend_dates_and_later_prepaid_cycles(client,monkeypatch):
    freeze(monkeypatch,datetime(2028,1,1,tzinfo=timezone.utc));u=register(client,'upgrade-current@example.test')
    with db() as c:
        purchase(c,u,'sub_lite_6');core.charge(c,u,'minutes',60,'已用');core.charge(c,u,'tokens',80000,'已用')
    freeze(monkeypatch,datetime(2028,1,16,12,tzinfo=timezone.utc))
    with db() as c:
        q,oid=checkout_and_pay(c,u,'sub_standard_1','upgrade')
        # Original discounted monthly price is 10900/6 cents, not the 1990 list price.
        assert q['amount']==1587 and q['details']['add_minutes']==120 and q['details']['add_tokens']==240000
        assert core.balance(c,u)=={'minutes':180,'tokens':320000}
        p=active_period(c,u);assert p['ends']=='2028-02-01T00:00:00+00:00' and json.loads(p['plan_snapshot'])['tier']=='standard'
        assert c.execute('SELECT COUNT(*) FROM subscription_periods WHERE user_id=?',(u,)).fetchone()[0]==6
        assert c.execute('SELECT billing_kind FROM orders WHERE id=?',(oid,)).fetchone()[0]=='upgrade'
        with pytest.raises(Exception):quote(c,u,u,'sub_lite_1')
    freeze(monkeypatch,datetime(2028,2,1,tzinfo=timezone.utc))
    with db() as c:
        assert core.balance(c,u)=={'minutes':120,'tokens':160000}
        assert json.loads(active_period(c,u)['plan_snapshot'])['tier']=='lite'

def test_restart_banks_unused_quota_defers_all_prepaid_periods_and_settles_inflight_use(client,monkeypatch):
    from app.ai_usage import reserve_ai,settle_ai
    freeze(monkeypatch,datetime(2028,1,1,tzinfo=timezone.utc));u=register(client,'restart@example.test')
    with db() as c:
        original=purchase(c,u,'sub_lite_6');core.charge(c,u,'minutes',20,'已用');use=reserve_ai(c,u,1,'处理中');old=active_period(c,u)['entitlement_id']
    freeze(monkeypatch,datetime(2028,1,16,tzinfo=timezone.utc))
    with db() as c:
        q,oid=checkout_and_pay(c,u,'sub_standard_1','restart')
        assert q['amount']==4990 and q['details']['carry_minutes']==100 and q['details']['future_months']==5
        b=core.balance_breakdown(c,u);assert b['subscription']=={'minutes':360,'tokens':640000};assert b['package']=={'minutes':100,'tokens':125800}
        settle_ai(c,use,200);assert core.balance_breakdown(c,u)['package']['tokens']==159800
        assert c.execute('SELECT kind,permanent FROM entitlements WHERE id=?',(old,)).fetchone()[:]==('package',1)
        p=active_period(c,u);assert p['starts']=='2028-01-16T00:00:00+00:00' and p['ends']=='2028-02-16T00:00:00+00:00'
        future=c.execute('SELECT * FROM subscription_periods WHERE order_id=? AND retired=0 ORDER BY starts',(original,)).fetchall()
        assert len(future)==5 and future[0]['starts']==p['ends'] and future[-1]['ends']=='2028-07-16T00:00:00+00:00'

def test_renewal_extends_without_refresh_and_lower_plan_is_blocked(client,monkeypatch):
    freeze(monkeypatch,datetime(2028,1,31,tzinfo=timezone.utc));u=register(client,'renewal@example.test')
    with db() as c:
        purchase(c,u,'sub_standard_1');core.charge(c,u,'minutes',10,'已用');q,oid=checkout_and_pay(c,u,'sub_standard_6')
        assert q['mode']=='renew' and q['details']['starts']=='2028-02-29T00:00:00+00:00'
        assert core.balance(c,u)['minutes']==350
        with pytest.raises(Exception):quote(c,u,u,'sub_lite_12','purchase')
    freeze(monkeypatch,datetime(2028,2,29,tzinfo=timezone.utc))
    with db() as c:assert core.balance(c,u)['minutes']==360

def test_late_upgrade_payment_is_banked_once_and_never_downgrades(client,monkeypatch):
    freeze(monkeypatch,datetime(2028,1,1,tzinfo=timezone.utc));u=register(client,'late-upgrade@example.test')
    with db() as c:
        purchase(c,u,'sub_lite_1');q=quote(c,u,u,'sub_standard_1','upgrade');snapshot=c.execute('SELECT snapshot FROM checkout_quotes WHERE id=?',(q['id'],)).fetchone()[0];oid=core.uid();cfg=pay.current_config()
        c.execute('INSERT INTO orders(id,user_id,plan,amount,status,created,plan_snapshot,payment_app_id,payment_gateway,seller_id,billing_kind) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(oid,u,'sub_standard_1',q['amount'],'pending',core.now(),snapshot,cfg['payment_app_id'],cfg['payment_gateway'],cfg['seller_id'],'subscription'))
    freeze(monkeypatch,datetime(2028,2,2,tzinfo=timezone.utc))
    with db() as c:
        trade={'out_trade_no':oid,'trade_status':'TRADE_SUCCESS','trade_no':core.uid(),'total_amount':str(Decimal(q['amount'])/100)}
        assert pay.apply_verified_trade(c,trade,'query');assert pay.apply_verified_trade(c,trade,'query')
        assert core.balance_breakdown(c,u)['package']['minutes']==q['details']['add_minutes']
        assert c.execute('SELECT fulfillment_note FROM orders WHERE id=?',(oid,)).fetchone()[0]

def test_package_premiums_stacking_and_point_conversion(client):
    assert TOKENS_PER_POINT==1000
    for p in PLANS.values():
        if p['kind']!='package' or p['price']==99:continue
        for s in PLANS.values():
            if s['kind']=='subscription':
                assert p['price']/p['minutes']>s['price']/s['months']/s['minutes']
                assert p['price']/p['tokens']>s['price']/s['months']/s['tokens']
    u=register(client,'stack@example.test')
    with db() as c:purchase(c,u,'pack_small');purchase(c,u,'pack_medium')
    q=client.get('/api/quota').json();assert q['display']=={'minutes':300,'points':400};assert q['display_bucket']=='package'
    with db() as c:purchase(c,u,'sub_lite_1')
    q=client.get('/api/quota').json();assert q['display']=={'minutes':120,'points':160};assert q['points']['package']==400


def test_quote_owner_scope_expiration_and_one_time_order_creation(client,monkeypatch):
    from app import main
    u=register(client,'quote-owner@example.test');monkeypatch.setattr(main,'enabled',lambda:True);monkeypatch.setattr(main,'payment_url',lambda order:'https://example.test/test-payment')
    q=client.post('/api/checkout/quote',json={'plan':'pack_small'}).json()
    other=TestClient(app);register(other,'quote-other@example.test')
    assert other.post('/api/orders',json={'plan':'pack_small','quote_id':q['id']}).status_code==409
    assert client.post('/api/orders',json={'plan':'pack_small','quote_id':q['id']}).status_code==200
    assert client.post('/api/orders',json={'plan':'pack_small','quote_id':q['id']}).status_code==409
    q=client.post('/api/checkout/quote',json={'plan':'pack_small'}).json()
    with db() as c:c.execute("UPDATE checkout_quotes SET expires='2000-01-01' WHERE id=?",(q['id'],))
    assert client.post('/api/orders',json={'plan':'pack_small','quote_id':q['id']}).status_code==409
    other.close()

@pytest.mark.parametrize('remaining',[1,.5,.25])
def test_current_upgrade_ignores_multi_month_selection_and_uses_exact_discount(remaining,client,monkeypatch):
    import math
    from fractions import Fraction
    start=datetime(2028,1,1,tzinfo=timezone.utc);freeze(monkeypatch,start);u=register(client,'exact-'+uuid.uuid4().hex[:8]+'@example.test')
    with db() as c:purchase(c,u,'sub_lite_6')
    freeze(monkeypatch,start+timedelta(days=31)*(1-remaining))
    with db() as c:
        q=quote(c,u,u,'sub_standard_12','upgrade')
        assert q['months']==1
        assert q['amount']==math.ceil((4990-Fraction(10900,6))*Fraction(remaining))
        assert q['details']['add_minutes']==240*remaining
        assert q['details']['add_tokens']==480000*remaining
        assert core.balance_breakdown(c,u)['package']=={'minutes':0,'tokens':0}
        assert c.execute('SELECT COUNT(*) FROM subscription_periods WHERE user_id=?',(u,)).fetchone()[0]==6

def test_no_conversion_or_partial_price_on_renewal(client,monkeypatch):
    freeze(monkeypatch,datetime(2028,1,1,tzinfo=timezone.utc));u=register(client,'no-renewal-conversion@example.test')
    with db() as c:purchase(c,u,'sub_standard_1');purchase(c,u,'pack_small');core.charge(c,u,'minutes',200,'已用')
    freeze(monkeypatch,datetime(2028,1,20,tzinfo=timezone.utc))
    with db() as c:
        before=core.balance_breakdown(c,u);q,_=checkout_and_pay(c,u,'sub_standard_12')
        assert q['mode']=='renew' and q['amount']==49900 and q['months']==12
        assert not any(k in q['details'] for k in ('carry_minutes','carry_tokens','add_minutes','ratio'))
        assert core.balance_breakdown(c,u)==before

def test_old_order_snapshot_keeps_old_package_price_and_credits(client):
    from app.catalog import order_plan
    u=register(client,'old-snapshot@example.test');cfg=pay.current_config();oid=core.uid()
    with db() as c:
        p={'name':'历史轻量额度包','kind':'package','price':990,'minutes':60,'tokens':50000,'permanent':True}
        c.execute('INSERT INTO orders(id,user_id,plan,amount,status,created,plan_snapshot,payment_app_id,payment_gateway,seller_id,billing_kind) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(oid,u,'pack_small',990,'pending',core.now(),json.dumps(p),cfg['payment_app_id'],cfg['payment_gateway'],cfg['seller_id'],'package'))
        assert pay.apply_verified_trade(c,{'out_trade_no':oid,'trade_status':'TRADE_SUCCESS','trade_no':core.uid(),'total_amount':'9.90'},'query')
        assert core.balance(c,u)=={'minutes':60,'tokens':50000}


def test_restart_notification_after_source_expiry_still_grants_the_full_purchased_term(client,monkeypatch):
    freeze(monkeypatch,datetime(2028,1,1,tzinfo=timezone.utc));u=register(client,'late-restart@example.test')
    with db() as c:
        purchase(c,u,'sub_lite_1');q=quote(c,u,u,'sub_standard_6','restart');snapshot=c.execute('SELECT snapshot FROM checkout_quotes WHERE id=?',(q['id'],)).fetchone()[0];oid=core.uid();cfg=pay.current_config()
        c.execute('INSERT INTO orders(id,user_id,plan,amount,status,created,plan_snapshot,payment_app_id,payment_gateway,seller_id,billing_kind) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(oid,u,'sub_standard_6',q['amount'],'pending',core.now(),snapshot,cfg['payment_app_id'],cfg['payment_gateway'],cfg['seller_id'],'subscription'))
    freeze(monkeypatch,datetime(2028,2,1,0,0,2,tzinfo=timezone.utc))
    with db() as c:
        trade={'out_trade_no':oid,'trade_status':'TRADE_SUCCESS','trade_no':core.uid(),'total_amount':'269.00'}
        assert pay.apply_verified_trade(c,trade,'query');assert pay.apply_verified_trade(c,trade,'query')
        assert core.balance_breakdown(c,u)=={'subscription':{'minutes':360,'tokens':640000},'package':{'minutes':120,'tokens':160000}}
        assert c.execute('SELECT COUNT(*) FROM subscription_periods WHERE order_id=?',(oid,)).fetchone()[0]==6
        assert active_period(c,u)['starts']=='2028-02-01T00:00:02+00:00'

def test_gateway_deadline_uses_china_timezone(monkeypatch):
    from urllib.parse import urlparse,parse_qs
    monkeypatch.setattr(pay,'enabled',lambda:True);monkeypatch.setattr(pay,'signed_params',lambda method,biz,**kw:{'biz_content':json.dumps(biz)})
    monkeypatch.setenv('PUBLIC_BASE_URL','https://example.test')
    url=pay.payment_url({'id':'deadline-test','plan':'pack_small','amount':1990,'plan_snapshot':json.dumps(PLANS['pack_small']),'payment_expires':'2028-01-01T00:00:00+00:00'})
    biz=json.loads(parse_qs(urlparse(url).query)['biz_content'][0]);assert biz['time_expire']=='2028-01-01 08:00:00'


def test_only_one_pending_subscription_order_per_wallet(client,monkeypatch):
    from app import main
    register(client,'parallel-subscription@example.test');monkeypatch.setattr(main,'enabled',lambda:True);monkeypatch.setattr(main,'payment_url',lambda order:'https://example.test/test-payment')
    first=client.post('/api/checkout/quote',json={'plan':'sub_lite_1'}).json();second=client.post('/api/checkout/quote',json={'plan':'sub_standard_1'}).json()
    assert client.post('/api/orders',json={'plan':'sub_lite_1','quote_id':first['id']}).status_code==200
    assert client.post('/api/orders',json={'plan':'sub_standard_1','quote_id':second['id']}).status_code==409
    assert client.post('/api/checkout/quote',json={'plan':'sub_standard_1'}).status_code==409



def test_prorated_upgrade_prices_cover_incremental_cost_at_every_tier_and_discount():
    from fractions import Fraction
    import math
    operating={'lite':2,'standard':3,'pro':5,}
    for group in [('lite','standard','pro')]:
        for old_index,old in enumerate(group):
            for new in group[old_index+1:]:
                high=PLANS['sub_'+new+'_1']
                for months in (1,6,12):
                    low=PLANS[f'sub_{old}_{months}']
                    for ratio in (Fraction(1,4),Fraction(1,2),Fraction(3,4),Fraction(1)):
                        price=Fraction(math.ceil((high['price']-Fraction(low['price'],months))*ratio),100)
                        cost=(Fraction(high['minutes']-low['minutes'],30)+Fraction(high['tokens']-low['tokens'],1000000)*16)*ratio
                        additional_ops=(operating[new]-operating[old])*ratio
                        assert price*Fraction(92,100)>cost+additional_ops,(old,new,months,ratio)
