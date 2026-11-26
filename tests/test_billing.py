import json, sqlite3
from datetime import datetime, timezone
from decimal import Decimal
import pytest
from test_app import client,register,grant
from app import core,pay
from app.db import db
from app.catalog import PLANS,PERPETUAL_EXPIRY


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
        assert core.balance_breakdown(c,u)=={'subscription':{'minutes':0,'requests':30},'package':{'minutes':1,'requests':2}}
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
        assert core.balance(c,u)=={'minutes':120,'requests':30}
        assert c.execute('SELECT COUNT(*) FROM billing_cycles WHERE order_id=?',(second,)).fetchone()[0]==0
    freeze(monkeypatch,datetime(2028,2,29,12,tzinfo=timezone.utc))
    with db() as c:
        c.execute('BEGIN IMMEDIATE');core.refresh_cycles(c,u);core.refresh_cycles(c,u)
        assert core.balance(c,u)=={'minutes':120,'requests':30}
        assert c.execute('SELECT COUNT(*) FROM billing_cycles WHERE order_id=?',(first,)).fetchone()[0]==2
    freeze(monkeypatch,datetime(2028,7,31,12,tzinfo=timezone.utc))
    with db() as c:
        c.execute('BEGIN IMMEDIATE');assert core.balance(c,u)=={'minutes':360,'requests':100}
        assert c.execute('SELECT COUNT(*) FROM billing_cycles WHERE order_id=?',(second,)).fetchone()[0]==1
    freeze(monkeypatch,datetime(2028,8,31,12,tzinfo=timezone.utc))
    with db() as c:assert core.balance(c,u)=={'minutes':0,'requests':0}


def test_permanent_package_survives_subscription_expiry_and_billing_shows_buckets(client,monkeypatch):
    u=register(client,'forever@example.test')
    with db() as c:
        c.execute('BEGIN IMMEDIATE');oid=purchase(c,u,'pack_small');purchase(c,u,'sub_lite_1')
    b=client.get('/api/billing').json()
    assert b['balance_breakdown']=={'subscription':{'minutes':120,'requests':30},'package':{'minutes':60,'requests':20}}
    ent=next(x for x in b['entitlements'] if x['order_id']==oid)
    assert ent['permanent']==1 and ent['expires'] is None and ent['active']
    freeze(monkeypatch,datetime(2099,1,1,tzinfo=timezone.utc))
    with db() as c:assert core.balance(c,u)=={'minutes':60,'requests':20}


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
        assert b['kind']=='subscription' and b['expires']=='2026-12-01' and b['minutes']==29


def test_catalog_margins_include_half_refunds_fees_and_operating_reserve():
    # Stress estimate: all 32KB count as input tokens, 2200 output tokens, 2x for half refunds.
    ai=Decimal('0.1632');minute=Decimal(1)/30
    for key,p in PLANS.items():
        if key=='test99':continue
        months=p.get('months',1);revenue=Decimal(p['price'])/100
        cost=(minute*p['minutes']+ai*p['requests'])*months
        reserve=(Decimal({'lite':2,'standard':3,'pro':5}[p['tier']])*months if p['kind']=='subscription' else Decimal({'pack_small':'.5','pack_medium':'1.5','pack_large':'4'}[key]))
        margin=(revenue*Decimal('.92')-cost-reserve)/revenue
        assert margin>Decimal('.14'),(key,margin)


def test_provider_rejects_unbounded_requests_before_network():
    from app.providers import chat
    import asyncio
    with pytest.raises(ValueError):asyncio.run(chat([{'role':'user','content':'a'*32000}],2200))
    with pytest.raises(ValueError):asyncio.run(chat([{'role':'user','content':'hi'}],2201))
