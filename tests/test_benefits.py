from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
from test_app import app, client, db, register
from test_billing import freeze, purchase
from test_upgrades import checkout_and_pay
from app import benefits, core
from app.ai_usage import reserve_ai, settle_ai


def setup_accounts(admin, member):
    aid = register(admin, uuid4().hex+'@example.test')
    with db() as c:
        c.execute('UPDATE users SET developer=1 WHERE id=?',(aid,))
    userid = register(member, uuid4().hex+'@example.test')
    return userid, f'/api/admin/users/{userid}/benefits'


def grant(client, path, kind, **params):
    return client.post(path,json={'request_key':str(uuid4()), 'kind':kind, **params})


def test_granted_subscription_and_cards(client):
    with TestClient(app) as member:
        userid, path = setup_accounts(client,member)
        cards = {'request_key':str(uuid4()),'kind':'refill','quantity':3}
        assert member.post(path,json=cards).status_code == 403
        assert client.post(path,json=cards).json() == client.post(path,json=cards).json() == {'quantity':3}
        assert client.post(path,json={**cards,'quantity':4}).status_code == 409
        card = member.get('/api/billing').json()['refill_cards']
        url = '/api/me/refill-cards/'+card['next_id']+'/redeem'
        assert card['count']==3 and not card['can_use']
        assert member.post(url,json={'period_id':'none','revision':0}).status_code == 409
        assert grant(client,path,'subscription',plan='pack_large').status_code == 400
        gift = {'request_key':str(uuid4()), 'kind':'subscription', 'plan':'sub_standard_6'}
        receipt = client.post(path,json=gift).json()
        assert receipt == client.post(path,json=gift).json()
        extra = grant(client,path,'subscription',plan='sub_lite_1').json()
        assert extra['starts'] == receipt['ends']
        bill = member.get('/api/billing').json()
        assert len(bill['periods']) == 7 and bill['orders'] == []
        assert bill['balance_breakdown']['subscription'] == {'minutes':360,'tokens':640000}
        current = bill['refill_cards']
        args = {'period_id':current['period_id'],'revision':current['revision']}
        assert client.post(url,json=args).status_code == 404
        assert member.post(url,json=args).status_code == 409  # Already full.
        with db() as c:
            core.charge(c,userid,'minutes',25,'转写')
            pending = reserve_ai(c,userid,1,'预留')
        assert member.post(url,json={**args,'revision':99}).status_code == 409
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes=list(pool.map(lambda _:member.post(url,json=args).json(),range(2)))
        assert outcomes[0] == outcomes[1] and outcomes[0]['added_minutes'] == 25
        with db() as c:
            core.charge(c,userid,'tokens',2000,'新用量')
            settle_ai(c,pending,500)
        after = member.get('/api/billing').json()
        assert after['periods'] == bill['periods'] and after['refill_cards']['count'] == 2
        assert after['balance_breakdown'] == {'subscription':{'minutes':360,'tokens':638000},'package':{'minutes':0,'tokens':0}}
        assert len([r for r in client.get('/api/admin/audit').json() if r['target_id']==userid]) == 3


def test_refill_prorated_paid_cycle_preserves_bank_and_next_month(client,monkeypatch):
    def at(day):
        stamp=datetime(2028,1,day,tzinfo=timezone.utc)
        freeze(monkeypatch,stamp)
        monkeypatch.setattr(benefits,'now',lambda:stamp.isoformat())
    at(1)
    with TestClient(app) as member:
        userid,path=setup_accounts(client,member)
        with db() as c:
            purchase(c,userid,'sub_lite_6')
            purchase(c,userid,'pack_small')
            core.charge(c,userid,'minutes',130,'跨两类扣减')
        at(16)
        with db() as c:
            checkout_and_pay(c,userid,'sub_standard_1','upgrade')
            core.charge(c,userid,'tokens',40000,'已用积分')
        assert grant(client,path,'refill',quantity=1).is_success
        view=member.get('/api/billing').json()
        card=view['refill_cards']
        assert 120 < card['minutes'] < 360
        assert card['can_use']
        assert member.post('/api/me/refill-cards/'+card['next_id']+'/redeem',
                           json={'period_id':card['period_id'],'revision':card['revision']}).is_success
        after=member.get('/api/billing').json()
        assert after['periods']==view['periods']
        assert after['balance_breakdown']['package']==view['balance_breakdown']['package']=={'minutes':50,'tokens':80000}
        assert after['balance_breakdown']['subscription']=={'minutes':card['minutes'],'tokens':round(1000*card['points'])}
        assert after['bucket_percent']['subscription']=={'minutes':100,'tokens':100}
        freeze(monkeypatch,datetime(2028,2,1,tzinfo=timezone.utc))
        with db() as c:
            assert core.balance_breakdown(c,userid)['subscription']=={'minutes':120,'tokens':160000}
