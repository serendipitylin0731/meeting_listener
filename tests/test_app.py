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
from app import providers

@pytest.fixture
def client():
    with TestClient(app) as c: yield c

def register(c,email):
    r=c.post('/api/register',json={'email':email,'password':'long-test-password','name':'测试'})
    assert r.status_code==200, r.text
    return r.json()['id']

def grant(userid,minutes=10,requests=10):
    with db() as c:c.execute('INSERT INTO entitlements VALUES(?,?,?,?,?,?,?,?)',(uid(),userid,None,'test',minutes,requests,expiry(30),now()))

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
    monkeypatch.setattr(providers,'submit_asr',submit);monkeypatch.setattr(providers,'query_asr',query)
    r=client.post(f'/api/meetings/{mid}/transcribe');assert r.status_code==200,r.text
    import time
    for _ in range(40):
        m=client.get(f'/api/meetings/{mid}').json()
        if m['status']=='已转写': break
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
    assert client.get('/api/me').json()['balance']['requests']==10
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
    for k,v in {'ALIPAY_APP_ID':'test-app','ALIPAY_PRIVATE_KEY_PATH':str(priv),'ALIPAY_PUBLIC_KEY_PATH':str(pub)}.items(): monkeypatch.setenv(k,v)
    order=client.post('/api/orders',json={'plan':'starter'}).json();assert order['url'].startswith('https://openapi.alipay.com/')
    params={'app_id':'test-app','out_trade_no':order['id'],'total_amount':'9.90','trade_status':'TRADE_SUCCESS','trade_no':'trade-unique-1','sign_type':'RSA2'}
    def sign(p):return base64.b64encode(private.sign(canonical(p,True).encode(),padding.PKCS1v15(),hashes.SHA256())).decode()
    wrong={**params,'total_amount':'0.01'};wrong['sign']=sign(wrong)
    assert client.post('/api/payments/alipay/notify',data=wrong).text=='failure'
    params['sign']=sign(params)
    assert client.post('/api/payments/alipay/notify',data=params).text=='success'
    assert client.post('/api/payments/alipay/notify',data=params).text=='success'
    assert client.get('/api/me').json()['balance']=={'minutes':60,'requests':50}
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
        c.execute('INSERT INTO entitlements VALUES(?,?,?,?,?,?,?,?)',(first,userid,order,'year',0,0,add_months(past,1).isoformat(),past.isoformat()))
        c.execute('INSERT INTO billing_cycles VALUES(?,?,?)',(order,0,first))
        refresh_cycles(c,userid); refresh_cycles(c,userid)
        current=c.execute('SELECT * FROM entitlements WHERE user_id=? AND expires>?',(userid,now())).fetchall()
        assert len(current)==1 and current[0]['minutes']==123 and current[0]['requests']==45
        assert c.execute('SELECT COUNT(*) n FROM billing_cycles WHERE order_id=?',(order,)).fetchone()['n']==2

def test_summary_extracts_only_sourced_actions(client,monkeypatch):
    userid=register(client,'summary@example.test');grant(userid)
    wid=client.get('/api/workspaces').json()[0]['id'];mid=client.post(f'/api/workspaces/{wid}/meetings',json={'title':'整理'}).json()['id'];sid=uid()
    with db() as c:c.execute('INSERT INTO segments VALUES(?,?,?,?,?,?,?)',(sid,mid,1000,5000,'发言人 1','请张三整理方案','请张三整理方案'))
    async def reply(*args,**kwargs):
        return '## 纪要\n整理方案 ['+sid[:8]+' 1秒]\n```json\n{"tasks":[{"title":"整理方案","owner":"张三","source":"'+sid[:8]+'"},{"title":"无依据","source":"badc0ffe"}]}\n```'
    monkeypatch.setattr(providers,'chat',reply)
    r=client.post(f'/api/meetings/{mid}/summary');assert r.status_code==200,r.text
    assert '```json' not in r.json()['summary']
    tasks=client.get(f'/api/meetings/{mid}').json()['tasks']
    assert len(tasks)==1 and tasks[0]['title']=='整理方案' and tasks[0]['source']==sid[:8]
    assert client.get('/api/me').json()['balance']['requests']==9
