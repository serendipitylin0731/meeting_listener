import uuid
from fastapi.testclient import TestClient
from test_app import client,register,grant
from app.main import app
from app import providers
from app.db import db,DATA
from app.core import uid,now,charge,balance,refund
from app.ai_usage import record_tokens,settle_ai


def setup_meeting(client,email='detail'):
    user=register(client,email+'@example.test');mid=client.post('/api/meetings',json={'title':'多录音会议'}).json()['id'];rids=[];sids=[]
    with db() as c:
        for n in range(2):
            rid=uid();rids.append(rid);c.execute('INSERT INTO recordings(id,meeting_id,title,source_type,created,status) VALUES(?,?,?,?,?,?)',(rid,mid,'录音'+str(n),'upload',now(),'已转写'))
            for j in range(3):
                sid=uid();sids.append(sid);c.execute('INSERT INTO segments(id,meeting_id,recording_id,start_ms,end_ms,speaker,speaker_id,text,original) VALUES(?,?,?,?,?,?,?,?,?)',(sid,mid,rid,j*1000,j*1000+900,'发言人 1','1',f'发言{n}-{j}',f'发言{n}-{j}'))
    return user,mid,rids,sids


def test_speaker_groups_scope_overrides_and_summary_versions(client,monkeypatch):
    u,mid,rs,ss=setup_meeting(client);grant(u)
    assert client.put('/api/segments/'+ss[1],json={'speaker':'特邀嘉宾','text':'校对的内容'}).status_code==200
    r=client.put(f'/api/recordings/{rs[0]}/speakers/1',json={'name':'林同学'});assert r.json()['updated']==2
    segs=client.get('/api/meetings/'+mid).json()['segments'];assert [x['speaker'] for x in segs[:3]]==['林同学','特邀嘉宾','林同学'];assert all(x['speaker']=='发言人 1' for x in segs[3:])
    assert client.get('/api/recordings/'+rs[0]).json()['speakers'][0]['name']=='林同学'
    assert client.put(f'/api/recordings/{rs[0]}/speakers/1',json={'name':'林同学','reset_overrides':True}).json()['updated']==3
    calls=[]
    async def reply(messages,*a,**kw):
        calls.append(messages);record_tokens(100,20);return '# 录音纪要\n已校对'
    monkeypatch.setattr(providers,'chat',reply)
    r=client.post(f'/api/recordings/{rs[0]}/summary');assert r.status_code==200,r.text
    assert '校对的内容' in str(calls) and '发言1-0' not in str(calls)
    assert client.put(f'/api/recordings/{rs[0]}/summary',json={'text':'手动版本'}).status_code==200
    assert len(client.get(f'/api/recordings/{rs[0]}/summary/versions').json())==2
    assert client.get(f'/api/recordings/{rs[1]}').json()['summary']==''
    assert client.post('/api/meetings/'+mid+'/tasks',json={'title':'旧任务'}).status_code==404
    assert client.get('/api/organizations').status_code==404
    assert all('business' not in p for p in client.get('/api/billing').json()['plans'])


def test_share_codes_expiry_revocation_scoping_and_read_only(client):
    u,mid,rs,ss=setup_meeting(client,'share');othermid=client.post('/api/meetings',json={'title':'保密'}).json()['id']
    for hours in (0,337):assert client.post(f'/api/meetings/{mid}/shares',json={'hours':hours}).status_code==422
    share=client.post(f'/api/meetings/{mid}/shares',json={'hours':336}).json();second=client.post(f'/api/meetings/{othermid}/shares',json={}).json()
    public=TestClient(app);r=public.post('/api/shares/redeem',json={'code':share['code'].lower()});assert r.status_code==200
    sid=r.json()['id'];meeting=public.get(f'/api/shared/{sid}/meeting');assert meeting.status_code==200
    assert len(meeting.json()['segments'])==6 and 'qa_context' not in meeting.json()
    assert public.get('/api/meetings/'+mid).status_code==401
    assert public.put('/api/segments/'+ss[0],json={'speaker':'evil','text':'changed'}).status_code==401
    assert public.post('/api/recordings/'+rs[0]+'/summary').status_code==401
    second_sid=public.post('/api/shares/redeem',json={'code':second['code']}).json()['id']
    assert public.get(f'/api/shared/{sid}/meeting').status_code==200 # concurrent scoped cookies
    assert public.get(f'/api/shared/{second_sid}/meeting').status_code==200
    assert public.get(f'/api/shared/{second_sid}/recordings/{rs[0]}/audio').status_code==404
    client.delete(f'/api/meetings/{mid}/shares/{sid}')
    assert public.get(f'/api/shared/{sid}/meeting').status_code==404
    assert public.post('/api/shares/redeem',json={'code':share['code']}).status_code==404
    with db() as c:c.execute("UPDATE meeting_shares SET expires='2020-01-01T00:00:00+00:00' WHERE id=?",(second_sid,))
    assert public.get(f'/api/shared/{second_sid}/meeting').status_code==404
    assert public.post('/api/shares/redeem',json={'code':second['code']}).status_code==404
    assert 'code_hash' not in str(client.get(f'/api/meetings/{mid}/shares').json())
    public.close()


def test_developer_unlimited_metering_grants_and_user_management(client):
    dev=register(client,'serendipity_lin@sjtu.edu.cn')
    assert not client.get('/api/me').json()['developer'] # email alone never grants role
    assert client.get('/api/admin/users').status_code==403
    with db() as c:c.execute('UPDATE users SET developer=1 WHERE id=?',(dev,))
    assert client.get('/api/quota').json()['unlimited']
    with db() as c:
        before=balance(c,dev);use=charge(c,dev,'tokens',34200,'test');settle_ai(c,use,1234);assert balance(c,dev)==before
        r=c.execute('SELECT * FROM usage WHERE id=?',(use,)).fetchone();assert r['amount']==1234 and r['unlimited']==1
        assert not c.execute('SELECT 1 FROM usage_allocations WHERE usage_id=?',(use,)).fetchone()
        fail=charge(c,dev,'minutes',1,'fail');refund(c,fail);refund(c,fail);assert c.execute('SELECT amount FROM usage WHERE id=?',(fail,)).fetchone()[0]==.5
    assert client.post('/api/orders',json={'plan':'pack_small'}).status_code==400
    peer=TestClient(app);target=register(peer,'managed@example.test');assert peer.get('/api/admin/users').status_code==403
    key=uuid.uuid4().hex;payload={'request_key':key,'minutes':10.5,'points':'2.345','reason':'测试发放'}
    assert client.post(f'/api/admin/users/{target}/credits',json=payload).status_code==200
    assert client.post(f'/api/admin/users/{target}/credits',json=payload).json()['duplicate']
    assert peer.get('/api/me').json()['balance']=={'minutes':10.5,'tokens':2345}
    assert client.post(f'/api/admin/users/{target}/credits',json={**payload,'minutes':11}).status_code==409
    assert client.post(f'/api/admin/users/{target}/credits',json={**payload,'request_key':uuid.uuid4().hex,'points':.0001}).status_code==422
    assert client.patch(f'/api/admin/users/{dev}',json={'disabled':True}).status_code==400
    assert client.patch(f'/api/admin/users/{target}',json={'disabled':True}).status_code==200
    assert peer.get('/api/me').status_code==401
    assert peer.post('/api/login',json={'email':'managed@example.test','password':'long-test-password'}).status_code==401
    client.patch(f'/api/admin/users/{target}',json={'disabled':False,'name':'已管理'})
    assert client.post(f'/api/admin/users/{target}/password',json={'password':'new-long-password'}).status_code==200
    assert peer.post('/api/login',json={'email':'managed@example.test','password':'new-long-password'}).status_code==200
    client.post(f'/api/admin/users/{target}/revoke-sessions')
    assert peer.get('/api/me').status_code==401
    assert len(client.get('/api/admin/audit').json())>=4
    assert 'password' not in str(client.get('/api/admin/users').json())
    peer.close()


def test_qa_all_transcripts_context_cache_invalidation_and_stale_results(client,monkeypatch):
    u,mid,rs,ss=setup_meeting(client,'allcontext');grant(u,requests=500)
    with db() as c:
        c.executemany('INSERT INTO segments(id,meeting_id,recording_id,start_ms,end_ms,speaker,text,original) VALUES(?,?,?,?,?,?,?,?)',[(uid(),mid,rs[0],j*1000,j*1000+999,'甲','早期讨论'+'长'*20,'原文') for j in range(1300)])
        c.execute('UPDATE segments SET text=? WHERE id=?',('尾部关键事实：预算800元，信息楼302',ss[-1]))
    tid=client.post(f'/api/meetings/{mid}/threads',json={'title':'全量问答'}).json()['id'];seen=[]
    async def reply(messages,*a,**kw):
        seen.append(str(messages));record_tokens(200,50)
        return '预算800元，信息楼302'
    monkeypatch.setattr(providers,'chat',reply)
    r=client.post(f'/api/threads/{tid}/messages',json={'text':'预算和地点？'});assert r.status_code==200,r.text
    assert r.json()['source_segments']==1306 and any('尾部关键事实' in s for s in seen)
    first=len(seen);r=client.post(f'/api/threads/{tid}/messages',json={'text':'再次确认'});assert r.status_code==200 and len(seen)==first+1
    client.put('/api/segments/'+ss[-1],json={'speaker':'乙','text':'更新地点信息楼303'})
    assert client.post(f'/api/threads/{tid}/messages',json={'text':'地点更新了吗'}).status_code==200
    assert any('信息楼303' in s for s in seen[first+1:])
    async def race(messages,*a,**kw):
        record_tokens(100,20)
        with db() as c:c.execute('UPDATE segments SET text=? WHERE id=?',('并发更新',ss[0]))
        return '旧上下文答案'
    monkeypatch.setattr(providers,'chat',race)
    assert client.post(f'/api/threads/{tid}/messages',json={'text':'竞争问题'}).status_code==409
    assert all(x['content']!='旧上下文答案' for x in client.get('/api/threads/'+tid).json()['messages'])


def test_retiring_old_enterprise_preserves_files_and_paid_quota(tmp_path,monkeypatch):
    from app import db as database
    monkeypatch.setattr(database,'DB',tmp_path/'retired.sqlite3');database.init()
    with database.db() as c:
        for who,email in [('founder','founder@example.test'),('wallet','internal@wallet.evidenceflow.invalid')]:c.execute('INSERT INTO users(id,email,password,name,created) VALUES(?,?,?,?,?)',(who,email,'unchanged-password-hash',who,now()))
        c.execute('INSERT INTO workspaces VALUES(?,?,?,?,?)',('legacy-workspace','wallet','旧资料','',now()));c.execute('INSERT INTO meetings(id,workspace_id,title,created) VALUES(?,?,?,?)',('legacy-meeting','legacy-workspace','旧会议',now()));c.execute('INSERT INTO recordings(id,meeting_id,title,source_type,created,audio_path) VALUES(?,?,?,?,?,?)',('legacy-audio','legacy-meeting','旧录音','upload',now(),'preserved.mp3'))
        c.execute('CREATE TABLE organizations(id TEXT PRIMARY KEY,owner_id TEXT,wallet_user_id TEXT,workspace_id TEXT)');c.execute('INSERT INTO organizations VALUES(?,?,?,?)',('old','founder','wallet','legacy-workspace'))
        c.execute('INSERT INTO entitlements(id,user_id,plan,minutes,requests,tokens,expires,created,permanent) VALUES(?,?,?,?,?,?,?,?,?)',('paid-credit','wallet','legacy-pack',100,0,50000,'9999-12-31T23:59:59+00:00',now(),1))
        c.execute("DELETE FROM schema_changes WHERE version='retire-enterprise-20261201'")
    database.init();database.init()
    with database.db() as c:
        assert c.execute("SELECT user_id FROM workspaces WHERE id='legacy-workspace'").fetchone()[0]=='founder'
        assert tuple(c.execute("SELECT user_id,minutes,tokens FROM entitlements WHERE id='paid-credit'").fetchone())==('founder',100,50000)
        assert c.execute("SELECT audio_path FROM recordings WHERE id='legacy-audio'").fetchone()[0]=='preserved.mp3'
        assert c.execute("SELECT password FROM users WHERE id='founder'").fetchone()[0]=='unchanged-password-hash'
        assert c.execute("SELECT disabled FROM users WHERE id='wallet'").fetchone()[0]==1
        assert not c.execute('PRAGMA foreign_key_check').fetchall()
