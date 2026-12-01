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
    assert stream['amounts'] == [{'value':'2.25','unit':'小时'}]
    assert not file['amounts'] and '授权' in file['note']
    assert wallet['amounts'] == [{'value':'35.10','unit':'CNY'}]
    assert len(requests) == 4
    assert 'fake-secret' not in result.text and 'secret-provider-diagnostics' not in result.text
    monkeypatch.delenv('VOLCENGINE_SECRET_KEY')
    monkeypatch.delenv('DEEPSEEK_API')
    result = client.get(path)
    assert all(not row['amounts'] and '待配置' in row['note'] for row in result.json()['rows'])
    assert len(requests) == 4
