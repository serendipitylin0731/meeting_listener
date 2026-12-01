import json
import hashlib

import httpx
from test_app import client, db, register
from app import provider_balances as providers


def test_admin_provider_queries_and_partial_failures(client, monkeypatch):
    path = '/api/admin/provider-balances'
    assert client.get(path).status_code == 401
    account = register(client, 'balance-admin@example.test')
    assert client.get(path).status_code == 403
    with db() as c:
        c.execute('UPDATE users SET developer=1 WHERE id=?', (account,))
    for key in ('VOLCENGINE_ACCESS_KEY','VOLCENGINE_SECRET_KEY','DEEPSEEK_API'):
        monkeypatch.setenv(key,'fake-secret')
    monkeypatch.setenv('DOUBAO_VOICE_PROJECT','audio-files')
    requests = []
    def respond(req):
        requests.append(req)
        if req.url.host == 'api.deepseek.com':
            assert req.url.path == '/user/balance'
            return httpx.Response(200,json={'is_available':True,'balance_infos':[
                {'currency':'CNY','total_balance':'0.07'}, {'currency':'USD','total_balance':'0'}]})
        assert req.url.host == providers.VOLC_HOST
        assert req.headers['X-Content-Sha256'] == hashlib.sha256(req.content).hexdigest()
        assert 'SignedHeaders=' in req.headers['Authorization']
        if req.url.params['Action'] == 'QueryBalanceAcct':
            assert req.method == 'GET'
            return httpx.Response(200,json={'Result':{'AvailableBalance':'35.10'}})
        body = json.loads(req.content)
        assert body['Types'] == ['prepaid']
        if body['ResourceIDs'] == [providers.FILE_RESOURCE]:
            assert body['ProjectName'] == 'audio-files'
            return httpx.Response(403,json={'error':'secret-provider-diagnostics'})
        assert req.method == 'POST' and body['ResourceIDs'] == [providers.STREAM_RESOURCE]
        return httpx.Response(200,json={'Result':{'TotalHarvests':[
            {'ResourceID':providers.STREAM_RESOURCE,'Unit':'小时','PurchasedAmount':2.5,'CurrentUsage':0.25},
            {'ResourceID':'other','Unit':'小时','PurchasedAmount':90,'CurrentUsage':0}]}})
    original = httpx.AsyncClient
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kwargs: original(transport=httpx.MockTransport(respond),**kwargs))
    result = client.get(path)
    assert result.headers['cache-control'] == 'private, no-store'
    deep, stream, file, wallet = result.json()['rows']
    assert deep['amounts'] == [{'unit':'CNY','value':'0.07'},{'unit':'USD','value':'0'}]
    assert stream['amounts'] == [{'value':'135.0','unit':'分钟'}]
    assert result.json()['user_quota']['cny_per_point'] == '0.008'
    assert not file['amounts'] and '授权' in file['note']
    assert wallet['amounts'] == [{'value':'35.10','unit':'CNY'}]
    assert len(requests) == 4
    assert 'fake-secret' not in result.text and 'secret-provider-diagnostics' not in result.text
    monkeypatch.delenv('VOLCENGINE_SECRET_KEY')
    monkeypatch.delenv('DEEPSEEK_API')
    result = client.get(path)
    assert all(not row['amounts'] and '待配置' in row['note'] for row in result.json()['rows'])
    assert len(requests) == 4


def test_sold_and_available_quota_do_not_double_count(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from decimal import Decimal
    from app import core, db as database, pay
    from app.benefits import grant_subscription
    from app.quota_report import quota_report
    from test_billing import freeze, purchase
    from test_upgrades import checkout_and_pay

    monkeypatch.setattr(database, 'DB', tmp_path/'report.sqlite')
    database.init()
    monkeypatch.setenv('ALIPAY_APP_ID', 'report-test')
    monkeypatch.setenv('ALIPAY_SELLER_ID', '2088000000000001')
    monkeypatch.setenv('ALIPAY_GATEWAY', pay.PRODUCTION_GATEWAY)
    def on(month, day):
        freeze(monkeypatch, datetime(2028,month,day,tzinfo=timezone.utc))
    def check(key, minutes, tokens):
        row = quota_report('deepseek-flash')['buckets'][key]
        assert row['minutes'] == minutes
        assert Decimal(row['ai_cny']) == Decimal(tokens) * Decimal('0.000008')

    on(1,1)
    with db() as c:
        for person in ('buyer','gift','admin'):
            c.execute('INSERT INTO users(id,email,name,password,created,developer) VALUES(?,?,?,?,?,?)',
                      (person,person+'@example.test',person,'',core.now(),int(person=='admin')))
        purchase(c,'buyer','sub_lite_6')
        purchase(c,'buyer','pack_small')
        core.charge(c,'buyer','minutes',4,'实时')
        core.charge(c,'buyer','minutes',6,'文件')
        core.charge(c,'buyer','tokens',500,'问答')
        grant_subscription(c,'gift','sub_lite_1',core.now())
        c.execute("INSERT INTO orders(id,user_id,plan,amount,status,created) VALUES('old','buyer','test99',99,'paid',?)",(core.now(),))
        c.execute("INSERT INTO orders(id,user_id,plan,amount,status,created) VALUES('pending','buyer','year',29900,'pending',?)",(core.now(),))
        c.execute("INSERT INTO orders(id,user_id,plan,amount,status,created,payment_gateway) VALUES('sandbox','buyer','year',29900,'paid',?,?)",
                  (core.now(),pay.SANDBOX_GATEWAY))
    check('sold_package',65,251000)
    check('sold_subscription',720,960000)
    check('available_package',60,80000)
    check('available_subscription',230,319500)
    check('scheduled_subscription',600,800000)
    on(1,16)
    with db() as c:
        q,_ = checkout_and_pay(c,'buyer','sub_standard_1','upgrade')
        dm,dt = q['details']['add_minutes'],q['details']['add_tokens']
        checkout_and_pay(c,'buyer','sub_pro_1','restart')
    check('sold_subscription',720+dm+900,960000+dt+1600000)
    check('sold_package',65,251000)
    check('available_package',60+110+dm,80000+159500+dt)
    check('scheduled_subscription',600,800000)
    on(2,17)
    # The buyer has not returned since rollover. The first queued month is already available.
    check('available_subscription',120,160000)
    check('scheduled_subscription',480,640000)
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM subscription_periods WHERE user_id='buyer' AND starts<=? AND ends>? AND entitlement_id IS NULL",
                         (core.now(), core.now())).fetchone()[0] == 1
    assert quota_report('unpriced-model')['buckets']['sold_package']['ai_cny'] is None
