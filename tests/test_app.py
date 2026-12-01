import asyncio, base64, os, subprocess
from pathlib import Path
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

# DATA_DIR must be set before importing the application.
import tempfile
os.environ['DATA_DIR']=tempfile.mkdtemp(prefix='evidenceflow-tests-')
os.environ['PUBLIC_BASE_URL']='https://example.test'
from fastapi.testclient import TestClient
from app.main import app
from app.db import db
from app.core import uid, now, expiry
from app.pay import canonical
from app.catalog import LEGACY_TOKEN_UNIT as U
from app import providers

@pytest.fixture
def client():
    with TestClient(app) as c: yield c

def register(c,email):
    r=c.post('/api/register',json={'email':email,'password':'long-test-password','name':'测试'})
    assert r.status_code==200, r.text
    return r.json()['id']

def grant(userid,minutes=10,requests=10):
    with db() as c:c.execute('INSERT INTO entitlements(id,user_id,order_id,plan,minutes,requests,expires,created,tokens) VALUES(?,?,?,?,?,?,?,?,?)',(uid(),userid,None,'test',minutes,requests,expiry(30),now(),requests*U))

def test_isolation_and_transcription(client,monkeypatch,tmp_path):
    user=register(client,'one@example.test');grant(user)
    wid=client.get('/api/workspaces').json()[0]['id']
    mid=client.post(f'/api/workspaces/{wid}/meetings',json={'title':'Private'}).json()['id']
    audio=tmp_path/'test.wav'
    subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','sine=frequency=440:duration=1','-y',str(audio)],check=True)
    with audio.open('rb') as f:
        r=client.post(f'/api/meetings/{mid}/audio',files={'file':('test.wav',f,'audio/wav')})
    assert r.status_code==200 and r.json()['estimated_minutes']==1
    async def submit(*args): pass
    async def query(*args): return {'utterances':[{'start_time':0,'end_time':800,'text':'测试会议','additions':{'speaker':'1'}}]}
    async def summary(*args,**kwargs):return '# 测试纪要'
    monkeypatch.setattr(providers,'submit_asr',submit);monkeypatch.setattr(providers,'query_asr',query);monkeypatch.setattr(providers,'chat',summary)
    r=client.post(f'/api/meetings/{mid}/transcribe');assert r.status_code==200,r.text
    import time
    for _ in range(40):
        m=client.get(f'/api/meetings/{mid}').json()
        if m['status'] in ('已转写','已完成'): break
        time.sleep(.05)
    assert m['segments'][0]['speaker']=='发言人 1'
    assert client.get('/api/me').json()['balance']['minutes']==9
    assert client.post(f'/api/meetings/{mid}/transcribe').status_code==409
    other=TestClient(app)
    register(other,'other@example.test')
    assert other.get(f'/api/meetings/{mid}').status_code==404
    assert other.get(f'/api/meetings/{mid}/audio').status_code==404
    assert other.post(f'/api/workspaces/{wid}/meetings',json={'title':'x'}).status_code==404
    other.close()

def test_agent_refunds_on_provider_failure_and_summary_edit(client,monkeypatch):
    user=register(client,'agent@example.test');grant(user)
    wid=client.get('/api/workspaces').json()[0]['id']
    mid=client.post(f'/api/workspaces/{wid}/meetings',json={'title':'x'}).json()['id']
    tid=client.post(f'/api/workspaces/{wid}/threads',json={'meeting_id':mid}).json()['id']
    async def fail(*args,**kwargs):raise RuntimeError('temporary')
    monkeypatch.setattr(providers,'chat',fail)
    assert client.post(f'/api/threads/{tid}/messages',json={'text':'发生了什么'}).status_code==502
    assert client.get('/api/me').json()['balance']['tokens']==9.5*U
    assert client.put(f'/api/meetings/{mid}/summary',json={'text':'初版'}).status_code==200
    async def success(*args,**kwargs):return '修改版'
    monkeypatch.setattr(providers,'chat',success)
    p=client.post(f'/api/threads/{tid}/proposals/{mid}',json={'text':'改写'}).json()['id']
    assert client.get(f'/api/meetings/{mid}').json()['summary']=='初版'
    assert client.post(f'/api/proposals/{p}/apply').status_code==200
    assert client.post(f'/api/proposals/{p}/apply').status_code==409
    assert client.get(f'/api/meetings/{mid}').json()['summary']=='修改版'

def test_signed_payment_idempotent_and_amount_checked(client,monkeypatch,tmp_path):
    user=register(client,'buyer@example.test')
    private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    priv=tmp_path/'private.pem';pub=tmp_path/'public.pem'
    priv.write_bytes(private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    pub.write_bytes(private.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
    for k,v in {'ALIPAY_APP_ID':'test-app','ALIPAY_SELLER_ID':'2088000000000001','ALIPAY_PRIVATE_KEY_PATH':str(priv),'ALIPAY_PUBLIC_KEY_PATH':str(pub),'ALIPAY_GATEWAY':'https://openapi.alipay.com/gateway.do'}.items(): monkeypatch.setenv(k,v)
    order=client.post('/api/orders',json={'plan':'pack_small'}).json();assert order['url'].startswith('https://openapi.alipay.com/')
    params={'app_id':'test-app','out_trade_no':order['id'],'total_amount':'19.90','trade_status':'TRADE_SUCCESS','trade_no':'trade-unique-1','seller_id':'2088000000000001','sign_type':'RSA2'}
    def sign(p):return base64.b64encode(private.sign(canonical(p,True).encode(),padding.PKCS1v15(),hashes.SHA256())).decode()
    wrong={**params,'total_amount':'0.01'};wrong['sign']=sign(wrong)
    assert client.post('/api/payments/alipay/notify',data=wrong).text=='failure'
    refund={**params,'out_biz_no':'refund-1','refund_fee':'19.90'};refund['sign']=sign(refund)
    assert client.post('/api/payments/alipay/notify',data=refund).text=='failure'
    assert client.get('/api/me').json()['balance']['minutes']==0
    params['sign']=sign(params)
    assert client.post('/api/payments/alipay/notify',data=params).text=='success'
    assert client.post('/api/payments/alipay/notify',data=params).text=='success'
    assert client.get('/api/me').json()['balance']=={'minutes':60,'tokens':80000}
    tamper={**params,'total_amount':'9.91'}
    assert client.post('/api/payments/alipay/notify',data=tamper).text=='failure'
    with db() as c: assert c.execute('SELECT COUNT(*) n FROM entitlements WHERE order_id=?',(order['id'],)).fetchone()['n']==1

def test_annual_month_boundaries_and_entitlement_snapshot(client):
    from datetime import datetime, timezone
    from app.core import add_months, refresh_cycles
    import json
    userid=register(client,'annual@example.test')
    assert add_months(datetime(2024,1,31,tzinfo=timezone.utc),1).day==29
    order=uid(); first=uid(); past=add_months(datetime.now(timezone.utc),-2)
    snapshot={'name':'annual','price':29900,'minutes':123,'requests':45,'days':365,'months':12}
    with db() as c:
        c.execute('INSERT INTO orders(id,user_id,plan,amount,status,created,paid_at,plan_snapshot) VALUES(?,?,?,?,?,?,?,?)',(order,userid,'year',29900,'paid',past.isoformat(),past.isoformat(),json.dumps(snapshot)))
        c.execute('INSERT INTO entitlements(id,user_id,order_id,plan,minutes,requests,expires,created) VALUES(?,?,?,?,?,?,?,?)',(first,userid,order,'year',0,0,add_months(past,1).isoformat(),past.isoformat()))
        c.execute('INSERT INTO billing_cycles VALUES(?,?,?)',(order,0,first))
        refresh_cycles(c,userid); refresh_cycles(c,userid)
        current=c.execute('SELECT * FROM entitlements WHERE user_id=? AND expires>?',(userid,now())).fetchall()
        assert len(current)==1 and current[0]['minutes']==123 and current[0]['requests']==45
        assert c.execute('SELECT COUNT(*) n FROM billing_cycles WHERE order_id=?',(order,)).fetchone()['n']==2

def test_summary_extracts_only_sourced_actions(client,monkeypatch):
    userid=register(client,'summary@example.test');grant(userid)
    wid=client.get('/api/workspaces').json()[0]['id'];mid=client.post(f'/api/workspaces/{wid}/meetings',json={'title':'整理'}).json()['id'];sid=uid()
    with db() as c:c.execute('INSERT INTO segments(id,meeting_id,start_ms,end_ms,speaker,text,original) VALUES(?,?,?,?,?,?,?)',(sid,mid,1000,5000,'发言人 1','请张三整理方案','请张三整理方案'))
    async def reply(*args,**kwargs):
        return '## 纪要\n整理方案 ['+sid[:8]+' 1秒]\n```json\n{"tasks":[{"title":"整理方案","owner":"张三","source":"'+sid[:8]+'"},{"title":"无依据","source":"badc0ffe"}]}\n```'
    monkeypatch.setattr(providers,'chat',reply)
    r=client.post(f'/api/meetings/{mid}/summary');assert r.status_code==200,r.text
    assert '```json' not in r.json()['summary']
    assert 'tasks' not in client.get(f'/api/meetings/{mid}').json()
    assert client.post(f'/api/meetings/{mid}/tasks',json={'title':'x'}).status_code==404
    assert client.get('/api/me').json()['balance']['tokens']==9*U

def test_query_response_checks_exact_signed_bytes_and_encoding(monkeypatch,tmp_path):
    from app.pay import verify_query_response
    private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    pub=tmp_path/'pub.pem'
    pub.write_bytes(private.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
    monkeypatch.setenv('ALIPAY_PUBLIC_KEY_PATH',str(pub))
    body='{"code":"40004","sub_code":"ACQ.TRADE_NOT_EXIST","msg":"交易不存在"}'
    sign=base64.b64encode(private.sign(body.encode('gbk'),padding.PKCS1v15(),hashes.SHA256())).decode()
    encoded=('{"alipay_trade_query_response":'+body+',"sign":"'+sign+'"}').encode('gbk')
    assert verify_query_response(encoded,'gbk')['sub_code']=='ACQ.TRADE_NOT_EXIST'
    with pytest.raises(Exception): verify_query_response(encoded.replace('40004'.encode(),'10000'.encode()),'gbk')
    repeated=('{"alipay_trade_query_response":'+body+',"sign":"'+sign+'","sign":"'+sign+'"}').encode('gbk')
    with pytest.raises(Exception): verify_query_response(repeated,'gbk')


def test_refresh_confirms_only_matching_verified_order_and_is_idempotent(client,monkeypatch,tmp_path):
    from app import main as module
    import uuid
    user=register(client,'reconcile@example.test')
    private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    priv=tmp_path/'private.pem';pub=tmp_path/'public.pem'
    priv.write_bytes(private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    pub.write_bytes(private.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
    for k,v in {'ALIPAY_APP_ID':'test-reconcile','ALIPAY_SELLER_ID':'2088000000000002','ALIPAY_PRIVATE_KEY_PATH':str(priv),'ALIPAY_PUBLIC_KEY_PATH':str(pub),'ALIPAY_GATEWAY':'https://openapi.alipay.com/gateway.do'}.items():monkeypatch.setenv(k,v)
    result=client.post('/api/orders',json={'plan':'pack_small'});assert result.status_code==200,result.text
    oid=result.json()['id']; trade='query-'+uuid.uuid4().hex
    bad={'code':'10000','out_trade_no':oid,'trade_status':'TRADE_SUCCESS','trade_no':trade,'total_amount':'0.01'}
    async def fake_query(order_id):return bad
    monkeypatch.setattr(module,'query_transaction',fake_query)
    assert client.post(f'/api/orders/{oid}/refresh').status_code==409
    assert client.get('/api/me').json()['balance']['minutes']==0
    bad['total_amount']='19.90';bad['seller_id']='2088000000000999'
    assert client.post(f'/api/orders/{oid}/refresh').status_code==409
    del bad['seller_id']
    assert client.post(f'/api/orders/{oid}/refresh').json()['status']=='paid'
    assert client.post(f'/api/orders/{oid}/refresh').json()['status']=='paid'
    assert client.get('/api/me').json()['balance']=={'minutes':60,'tokens':80000}
    with db() as c:assert c.execute('SELECT COUNT(*) n FROM entitlements WHERE order_id=?',(oid,)).fetchone()['n']==1


def test_payment_prevents_cross_environment_and_rejects_wrong_seller(client,monkeypatch,tmp_path):
    register(client,'environment@example.test')
    private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    priv=tmp_path/'private.pem';pub=tmp_path/'public.pem'
    priv.write_bytes(private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    pub.write_bytes(private.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
    for k,v in {'ALIPAY_APP_ID':'env-test','ALIPAY_SELLER_ID':'2088000000000003','ALIPAY_PRIVATE_KEY_PATH':str(priv),'ALIPAY_PUBLIC_KEY_PATH':str(pub),'ALIPAY_GATEWAY':'https://openapi.alipay.com/gateway.do'}.items():monkeypatch.setenv(k,v)
    oid=client.post('/api/orders',json={'plan':'pack_small'}).json()['id']
    params={'app_id':'env-test','out_trade_no':oid,'total_amount':'19.90','trade_status':'TRADE_SUCCESS','trade_no':'seller-check','seller_id':'2088000000000004','sign_type':'RSA2'}
    params['sign']=base64.b64encode(private.sign(canonical(params,True).encode(),padding.PKCS1v15(),hashes.SHA256())).decode()
    assert client.post('/api/payments/alipay/notify',data=params).text=='failure'
    assert client.get('/api/me').json()['balance']['minutes']==0
    monkeypatch.setenv('ALIPAY_APP_ID','another-app')
    assert client.post(f'/api/orders/{oid}/pay').status_code==409
    assert client.post(f'/api/orders/{oid}/refresh').status_code==409


def test_closed_notification_never_grants_credit(client,monkeypatch,tmp_path):
    register(client,'closed@example.test')
    private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    priv=tmp_path/'private.pem';pub=tmp_path/'public.pem'
    priv.write_bytes(private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    pub.write_bytes(private.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
    for k,v in {'ALIPAY_APP_ID':'test-closed','ALIPAY_SELLER_ID':'2088000000000005','ALIPAY_PRIVATE_KEY_PATH':str(priv),'ALIPAY_PUBLIC_KEY_PATH':str(pub),'ALIPAY_GATEWAY':'https://openapi.alipay.com/gateway.do'}.items():monkeypatch.setenv(k,v)
    oid=client.post('/api/orders',json={'plan':'pack_small'}).json()['id']
    p={'app_id':'test-closed','out_trade_no':oid,'total_amount':'19.90','trade_status':'TRADE_CLOSED','trade_no':'closed-trade','seller_id':'2088000000000005','refund_fee':'0.00','gmt_refund':'null','out_biz_no':'null','sign_type':'RSA2'}
    p['sign']=base64.b64encode(private.sign(canonical(p,True).encode(),padding.PKCS1v15(),hashes.SHA256())).decode()
    assert client.post('/api/payments/alipay/notify',data=p).text=='success'
    assert client.post('/api/payments/alipay/notify',data=p).text=='success'
    assert client.get('/api/me').json()['balance']['minutes']==0
    assert client.post(f'/api/orders/{oid}/pay').status_code==409


def test_transcription_submission_timeout_reconciles_same_task(client,monkeypatch,tmp_path):
    import httpx,time
    userid=register(client,'ambiguous@example.test');grant(userid)
    wid=client.get('/api/workspaces').json()[0]['id'];mid=client.post(f'/api/workspaces/{wid}/meetings',json={'title':'timeout'}).json()['id']
    audio=tmp_path/'timeout.wav'
    subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','sine=frequency=440:duration=1','-y',str(audio)],check=True)
    with audio.open('rb') as f:assert client.post(f'/api/meetings/{mid}/audio',files={'file':('test.wav',f,'audio/wav')}).status_code==200
    seen=[]
    async def submit(task,url):
        seen.append(task);raise httpx.ReadTimeout('timeout')
    async def query(task):
        assert task==seen[0]
        return {'utterances':[{'start_time':0,'end_time':800,'text':'恢复成功'}]}
    async def summary(*args,**kwargs):return '# 恢复后的纪要'
    monkeypatch.setattr(providers,'submit_asr',submit);monkeypatch.setattr(providers,'query_asr',query);monkeypatch.setattr(providers,'chat',summary)
    result=client.post(f'/api/meetings/{mid}/transcribe')
    assert result.status_code==200 and '核查' in result.json()['message']
    for _ in range(30):
        meeting=client.get(f'/api/meetings/{mid}').json()
        if meeting['status'] in ('已转写','已完成'):break
        time.sleep(.05)
    assert meeting['segments'][0]['text']=='恢复成功'
    assert client.get('/api/me').json()['balance']['minutes']==9
    assert len(seen)==1


def test_end_to_end_reconcile_verifies_signed_alipay_response(client,monkeypatch,tmp_path):
    import json,httpx
    from urllib.parse import parse_qs
    from app import pay
    register(client,'gateway@example.test')
    private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    priv=tmp_path/'private.pem';pub=tmp_path/'public.pem'
    priv.write_bytes(private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    pub.write_bytes(private.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
    for k,v in {'ALIPAY_APP_ID':'mock-gateway','ALIPAY_SELLER_ID':'2088000000000006','ALIPAY_PRIVATE_KEY_PATH':str(priv),'ALIPAY_PUBLIC_KEY_PATH':str(pub),'ALIPAY_GATEWAY':'https://openapi.alipay.com/gateway.do'}.items():monkeypatch.setenv(k,v)
    oid=client.post('/api/orders',json={'plan':'pack_small'}).json()['id']
    def gateway(request):
        params={k:v[0] for k,v in parse_qs(request.content.decode()).items()}
        private.public_key().verify(base64.b64decode(params['sign']),canonical(params).encode(),padding.PKCS1v15(),hashes.SHA256())
        assert params['method']=='alipay.trade.query' and json.loads(params['biz_content'])['out_trade_no']==oid
        node=json.dumps({'code':'10000','msg':'成功','out_trade_no':oid,'trade_no':'mock-gateway-trade','trade_status':'TRADE_SUCCESS','total_amount':'19.90'},ensure_ascii=False,separators=(',',':'))
        signature=base64.b64encode(private.sign(node.encode('gbk'),padding.PKCS1v15(),hashes.SHA256())).decode()
        return httpx.Response(200,content=('{"alipay_trade_query_response":'+node+',"sign":"'+signature+'"}').encode('gbk'),headers={'Content-Type':'text/html;charset=GBK'})
    original=httpx.AsyncClient
    monkeypatch.setattr(pay.httpx,'AsyncClient',lambda **kw:original(transport=httpx.MockTransport(gateway),**kw))
    result=client.post(f'/api/orders/{oid}/refresh')
    assert result.status_code==200 and result.json()['status']=='paid'
    assert client.get('/api/me').json()['balance']['minutes']==60


def test_live_checkout_requires_seller_and_public_https(monkeypatch,tmp_path):
    from app.pay import enabled
    private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    priv=tmp_path/'private.pem';pub=tmp_path/'public.pem'
    priv.write_bytes(private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    pub.write_bytes(private.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
    for k,v in {'ALIPAY_APP_ID':'test-config','ALIPAY_PRIVATE_KEY_PATH':str(priv),'ALIPAY_PUBLIC_KEY_PATH':str(pub),'ALIPAY_GATEWAY':'https://openapi.alipay.com/gateway.do','PUBLIC_BASE_URL':'https://example.test'}.items():monkeypatch.setenv(k,v)
    monkeypatch.delenv('ALIPAY_SELLER_ID',raising=False)
    assert not enabled()
    monkeypatch.setenv('ALIPAY_SELLER_ID','2088000000000007')
    assert enabled()
    monkeypatch.setenv('PUBLIC_BASE_URL','http://127.0.0.1:8000')
    assert not enabled()


@pytest.mark.parametrize('summary_fails',[False,True])
def test_transcription_automatically_summarizes_or_refunds_ai_credit(client,monkeypatch,tmp_path,summary_fails):
    import time,uuid
    userid=register(client,'autosummary-'+uuid.uuid4().hex[:8]+'@example.test');grant(userid,minutes=3,requests=2)
    wid=client.get('/api/workspaces').json()[0]['id'];mid=client.post(f'/api/workspaces/{wid}/meetings',json={'title':'自动纪要'}).json()['id']
    audio=tmp_path/'audio.wav'
    subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','sine=frequency=440:duration=1','-y',str(audio)],check=True)
    with audio.open('rb') as f:assert client.post(f'/api/meetings/{mid}/audio',files={'file':('audio.wav',f,'audio/wav')}).status_code==200
    async def submit(*args):pass
    async def query(*args):return {'utterances':[{'start_time':0,'end_time':900,'text':'会议确定下一步'}]}
    async def chat(*args,**kwargs):
        if summary_fails:raise RuntimeError('temporarily unavailable')
        return '# 自动纪要\n已确定下一步'
    monkeypatch.setattr(providers,'submit_asr',submit);monkeypatch.setattr(providers,'query_asr',query);monkeypatch.setattr(providers,'chat',chat)
    assert client.post(f'/api/meetings/{mid}/transcribe').status_code==200
    for _ in range(50):
        meeting=client.get(f'/api/meetings/{mid}').json()
        if meeting['summary_state'] in ('done','failed'):break
        time.sleep(.05)
    assert meeting['summary_state']==('failed' if summary_fails else 'done')
    assert meeting['segments'][0]['text']=='会议确定下一步'
    assert bool(meeting['summary']) is (not summary_fails)
    assert client.get('/api/me').json()['balance']=={'minutes':2,'tokens':(1.5 if summary_fails else 1)*U}


def test_long_transcript_summary_processes_all_segments_and_charges_per_call(client,monkeypatch):
    import uuid
    userid=register(client,'long-'+uuid.uuid4().hex[:8]+'@example.test');grant(userid,minutes=3,requests=15)
    wid=client.get('/api/workspaces').json()[0]['id'];mid=client.post(f'/api/workspaces/{wid}/meetings',json={'title':'长会议'}).json()['id']
    ids=[uid(),uid()]
    with db() as c:
        for n,sid in enumerate(ids):c.execute('INSERT INTO segments(id,meeting_id,start_ms,end_ms,speaker,text,original) VALUES(?,?,?,?,?,?,?)',(sid,mid,n*1000,(n+1)*1000,'发言人',('甲' if n==0 else '乙')*4000,('甲' if n==0 else '乙')*4000))
    calls=[]
    async def chat(messages,max_tokens=1500):
        calls.append(messages)
        if 'Markdown' in messages[0]['content']:return '# 纪要\n```json\n{"tasks":[]}\n```'
        return '已整理并保留原始证据。'
    monkeypatch.setattr(providers,'chat',chat)
    before=client.get(f'/api/meetings/{mid}').json()
    assert before['summary_units']>1
    result=client.post(f'/api/meetings/{mid}/summary')
    assert result.status_code==200,result.text
    assert len(calls)==before['summary_units']
    inputs='\n'.join(call[-1]['content'] for call in calls)
    assert all(sid[:8] in inputs for sid in ids)
    assert client.get('/api/me').json()['balance']['tokens']==(15-before['summary_units'])*U


def test_long_summary_failure_refunds_half_reserved_units(client,monkeypatch):
    import uuid
    userid=register(client,'longfail-'+uuid.uuid4().hex[:8]+'@example.test');grant(userid,minutes=3,requests=15)
    wid=client.get('/api/workspaces').json()[0]['id'];mid=client.post(f'/api/workspaces/{wid}/meetings',json={'title':'长会议失败'}).json()['id']
    with db() as c:c.execute('INSERT INTO segments(id,meeting_id,start_ms,end_ms,speaker,text,original) VALUES(?,?,?,?,?,?,?)',(uid(),mid,0,1000,'发言人','甲'*8000,'甲'*8000))
    calls=[]
    async def fail(messages,max_tokens=1500):
        calls.append(1)
        if len(calls)==2:raise RuntimeError('provider failed')
        return '阶段纪要'
    monkeypatch.setattr(providers,'chat',fail)
    assert client.get(f'/api/meetings/{mid}').json()['summary_units']>1
    assert client.post(f'/api/meetings/{mid}/summary').status_code==502
    assert client.get('/api/me').json()['balance']['tokens']==(15-client.get(f'/api/meetings/{mid}').json()['summary_units']/2)*U


def test_failed_transcription_refunds_exactly_half_and_records_usage(client,monkeypatch,tmp_path):
    import uuid
    userid=register(client,'refund-'+uuid.uuid4().hex[:8]+'@example.test');grant(userid,minutes=3,requests=2)
    wid=client.get('/api/workspaces').json()[0]['id'];mid=client.post(f'/api/workspaces/{wid}/meetings',json={'title':'失败'}).json()['id']
    audio=tmp_path/'failure.wav'
    subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','sine=frequency=440:duration=1','-y',str(audio)],check=True)
    with audio.open('rb') as f:assert client.post(f'/api/meetings/{mid}/audio',files={'file':('audio.wav',f,'audio/wav')}).status_code==200
    async def fail(*args):raise RuntimeError('语音服务拒绝')
    monkeypatch.setattr(providers,'submit_asr',fail)
    assert client.post(f'/api/meetings/{mid}/transcribe').status_code==502
    assert client.get('/api/me').json()['balance']['minutes']==2.5
    usage=client.get('/api/billing').json()['usage']
    assert len(usage)==1 and usage[0]['amount']==0.5 and usage[0]['refunded']==0.5


def test_half_refund_is_idempotent_and_handles_multiple_packages(client):
    import uuid
    from app.core import charge,refund
    userid=register(client,'split-'+uuid.uuid4().hex[:8]+'@example.test')
    grant(userid,minutes=.5,requests=0);grant(userid,minutes=3,requests=0)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        usage=charge(c,userid,'minutes',3,'处理失败')
        refund(c,usage);refund(c,usage)
        assert c.execute('SELECT SUM(minutes) n FROM entitlements WHERE user_id=?',(userid,)).fetchone()['n']==2
        assert c.execute('SELECT amount FROM usage WHERE id=?',(usage,)).fetchone()['amount']==1.5
        assert c.execute('SELECT SUM(amount) n FROM usage_allocations WHERE usage_id=?',(usage,)).fetchone()['n']==1.5
        assert c.execute('SELECT amount FROM usage_refunds WHERE usage_id=?',(usage,)).fetchone()['amount']==1.5


def test_temporary_test_plan_is_opt_in_and_paid_order_survives_disable(client,monkeypatch,tmp_path):
    import json, sys, uuid
    from app import pay
    code="from app.pay import PLANS; import json; print(json.dumps(PLANS.get('test99')))"
    clean={**os.environ,'ENABLE_TEST_PLAN':'false'}
    enabled={**clean,'ENABLE_TEST_PLAN':'true'}
    assert json.loads(subprocess.check_output([sys.executable,'-c',code],env=clean,text=True)) is None
    plan=json.loads(subprocess.check_output([sys.executable,'-c',code],env=enabled,text=True))
    assert (plan['price'],plan['minutes'],plan['tokens'],plan['permanent'])==(99,5,171000,True)
    userid=register(client,'test99-'+uuid.uuid4().hex[:8]+'@example.test')
    private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    priv=tmp_path/'test99-private.pem';pub=tmp_path/'test99-public.pem'
    priv.write_bytes(private.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    pub.write_bytes(private.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
    for k,v in {'ALIPAY_APP_ID':'test-app','ALIPAY_SELLER_ID':'2088000000000001','ALIPAY_PRIVATE_KEY_PATH':str(priv),'ALIPAY_PUBLIC_KEY_PATH':str(pub),'ALIPAY_GATEWAY':'https://openapi.alipay.com/gateway.do'}.items():monkeypatch.setenv(k,v)
    monkeypatch.setitem(pay.PLANS,'test99',plan)
    result=client.post('/api/orders',json={'plan':'test99'})
    assert result.status_code==200
    order=result.json()
    with db() as c:
        row=c.execute('SELECT amount,plan_snapshot FROM orders WHERE id=?',(order['id'],)).fetchone()
        assert row['amount']==99 and json.loads(row['plan_snapshot'])==plan
    monkeypatch.delitem(pay.PLANS,'test99')
    params={'app_id':'test-app','out_trade_no':order['id'],'total_amount':'0.99','trade_status':'TRADE_SUCCESS','trade_no':'test99-'+uuid.uuid4().hex,'seller_id':'2088000000000001','sign_type':'RSA2'}
    params['sign']=base64.b64encode(private.sign(canonical(params,True).encode(),padding.PKCS1v15(),hashes.SHA256())).decode()
    assert client.post('/api/payments/alipay/notify',data=params).text=='success'
    assert client.post('/api/payments/alipay/notify',data=params).text=='success'
    assert client.get('/api/me').json()['balance']=={'minutes':5,'tokens':171000}
    with db() as c: assert c.execute('SELECT COUNT(*) n FROM entitlements WHERE order_id=?',(order['id'],)).fetchone()['n']==1


@pytest.mark.parametrize(('platform', 'filename', 'media_type'), [
    ('android', 'EvidenceFlow-Android-1.0.1.apk', 'application/vnd.android.package-archive'),
    ('windows', 'EvidenceFlow-Windows-1.0.0-x64.exe', 'application/vnd.microsoft.portable-executable'),
    ('macos', 'EvidenceFlow-macOS-1.0.0-universal.dmg', 'application/x-apple-diskimage'),
    ('linux', 'EvidenceFlow-Linux-1.0.0-amd64.deb', 'application/vnd.debian.binary-package'),
])
def test_public_installer_download(client, tmp_path, monkeypatch, platform, filename, media_type):
    from app import main
    monkeypatch.setattr(main, 'RELEASE_DIR', tmp_path)
    url = f'/download/{platform}'
    assert client.get(url).status_code == 404
    installer = tmp_path / filename
    installer.write_bytes(b'installer-content')
    r = client.get(url)
    assert r.status_code == 200 and r.content == installer.read_bytes()
    assert r.headers['content-type'] == media_type
    assert r.headers['content-disposition'] == f'attachment; filename="{filename}"'
    head = client.head(url)
    assert head.status_code == 200 and head.content == b''
    assert head.headers['content-length'] == str(installer.stat().st_size)
    partial = client.get(url, headers={'Range': 'bytes=0-3'})
    assert partial.status_code == 206 and partial.content == b'inst'


def test_downloads_only_serve_named_installers(client, tmp_path, monkeypatch):
    from app import main
    monkeypatch.setattr(main, 'RELEASE_DIR', tmp_path)
    private = tmp_path / 'evidenceflow-private.tar'
    private.write_bytes(b'private test data')
    (tmp_path / 'EvidenceFlow-Windows-1.0.0-x64.exe').symlink_to(private)
    for path in ('windows', private.name, 'android/' + private.name,
                 '%2e%2e%2frelease%2f' + private.name, 'ios'):
        assert client.get('/download/' + path).status_code == 404
