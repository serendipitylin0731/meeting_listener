import asyncio,gzip,struct,json,subprocess,uuid
import pytest
from test_app import client,register,grant
from app.db import db
from app import providers
from app.core import uid

def setup_meeting(c):
    user=register(c,'recordings-'+uuid.uuid4().hex[:8]+'@example.test');grant(user,minutes=20,requests=20)
    mid=c.post('/api/meetings',json={'title':'多个片段'}).json()['id'];return user,mid

@pytest.fixture
def wav(tmp_path):
    path=tmp_path/'part.wav';subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','sine=frequency=440:duration=1','-y',str(path)],check=True);return path

def upload(c,mid,wav,name='part.wav'):
    with wav.open('rb') as f:r=c.post(f'/api/meetings/{mid}/recordings',files={'file':(name,f,'audio/wav')})
    assert r.status_code==200,r.text
    return r.json()['id']

def test_multiple_recordings_tags_move_merge_and_ownership(client,wav):
    user,mid=setup_meeting(client);a=upload(client,mid,wav,'第一段.wav');b=upload(client,mid,wav,'第二段.wav')
    r=client.put(f'/api/recordings/{a}',json={'title':'方案讨论','tags':[' 设计 ','#DESIGN','设计']});assert r.json()['tags']==['设计','design']
    assert len(client.get(f'/api/meetings/{mid}').json()['recordings'])==2
    assert len(client.get('/api/meetings',params={'tag':'设计'}).json())==1
    target=client.post('/api/meetings',json={'title':'合并目标'}).json()['id']
    with db() as c:
        c.execute('INSERT INTO segments(id,meeting_id,recording_id,start_ms,end_ms,speaker,text,original) VALUES(?,?,?,?,?,?,?,?)',('aabbccdd'+uid()[8:],mid,a,0,900,'A','决策','决策'))
    assert client.post(f'/api/recordings/{a}/move',json={'target_meeting_id':target}).status_code==200
    assert client.get(f'/api/meetings/{mid}').json()['recordings'][0]['id']==b
    m=client.get(f'/api/meetings/{target}').json();assert m['segments'][0]['recording_id']==a and m['recordings'][0]['tags']==['design','设计']
    assert client.post(f'/api/meetings/{mid}/merge',json={'target_meeting_id':target}).status_code==200
    assert client.get(f'/api/meetings/{mid}').status_code==404
    assert len(client.get(f'/api/meetings/{target}').json()['recordings'])==2
    other=__import__('fastapi').testclient.TestClient(__import__('app.main',fromlist=['app']).app)
    register(other,'other-recordings-'+uuid.uuid4().hex[:6]+'@example.test')
    assert other.get(f'/api/recordings/{a}/audio').status_code==404
    assert other.put(f'/api/recordings/{a}',json={'title':'bad','tags':[]}).status_code==404
    assert other.post(f'/api/meetings/{target}/merge',json={'target_meeting_id':target}).status_code==404
    other.close()

def test_each_transcription_only_replaces_its_recording(client,monkeypatch,wav):
    _,mid=setup_meeting(client);a=upload(client,mid,wav);b=upload(client,mid,wav)
    async def submit(*a):pass
    calls=0
    async def query(*args):
        nonlocal calls;calls+=1;return {'utterances':[{'start_time':0,'end_time':500,'text':f'录音{calls}'}]}
    async def chat(*args,**kwargs):return '综合会议纪要'
    monkeypatch.setattr(providers,'submit_asr',submit);monkeypatch.setattr(providers,'query_asr',query);monkeypatch.setattr(providers,'chat',chat)
    assert client.post(f'/api/recordings/{a}/transcribe').status_code==200
    import time
    for _ in range(40):
        m=client.get(f'/api/meetings/{mid}').json()
        if len(m['segments'])==1:break
        time.sleep(.03)
    assert m['segments'][0]['recording_id']==a and not m['summary']
    assert client.post(f'/api/recordings/{b}/transcribe').status_code==200
    for _ in range(40):
        m=client.get(f'/api/meetings/{mid}').json()
        if len(m['segments'])==2 and m['summary']:break
        time.sleep(.03)
    assert {s['recording_id'] for s in m['segments']}=={a,b}
    assert m['summary']=='综合会议纪要' and m['summary_stale']==0
    assert client.post(f'/api/recordings/{a}/transcribe').status_code==409

def test_live_and_uploaded_recordings_coexist_and_live_text_persists(client,monkeypatch,wav):
    _,mid=setup_meeting(client);uploaded=upload(client,mid,wav);rid=client.post(f'/api/meetings/{mid}/recordings/live').json()['id']
    class Upstream:
        def __init__(self):self.queue=asyncio.Queue()
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        def __aiter__(self):return self
        async def __anext__(self):
            msg=await self.queue.get()
            if msg is None:raise StopAsyncIteration
            return msg
        async def send(self,packet):
            if packet[1]>>4==2 and packet[1]&15==0:
                data=gzip.compress(json.dumps({'result':{'text':'实时讨论已保存'}}).encode());await self.queue.put(bytes([0x11,0x90,0x11,0])+struct.pack('>I',len(data))+data)
            elif packet[1]>>4==2 and packet[1]&15==2:await self.queue.put(None)
    import websockets
    monkeypatch.setattr(websockets,'connect',lambda *a,**k:Upstream())
    with client.websocket_connect(f'/api/recordings/{rid}/live') as ws:
        ws.send_bytes(b'\0'*3200)
        assert ws.receive_json()['text']=='实时讨论已保存'
        added=upload(client,mid,wav,'监听期间上传.wav')
        assert client.post(f'/api/recordings/{uploaded}/move',json={'target_meeting_id':client.post('/api/meetings',json={'title':'目标'}).json()['id']}).status_code==409
        ws.send_text('stop');assert ws.receive_json()['finished']
    m=client.get(f'/api/meetings/{mid}').json();assert len(m['recordings'])==3
    live=next(r for r in m['recordings'] if r['id']==rid)
    assert live['has_audio'] and live['live_text']=='实时讨论已保存' and live['transcript_kind']=='live'
    assert next(s for s in m['segments'] if s['recording_id']==rid)['text']=='实时讨论已保存'


def test_legacy_audio_segments_jobs_migrate_idempotently(tmp_path,monkeypatch):
    import sqlite3
    from app import db as database
    path=tmp_path/'legacy.sqlite3';monkeypatch.setattr(database,'DB',path)
    c=sqlite3.connect(path);c.executescript("""
    CREATE TABLE users(id TEXT PRIMARY KEY,email TEXT UNIQUE NOT NULL,password TEXT NOT NULL,name TEXT NOT NULL,created TEXT NOT NULL);
    CREATE TABLE workspaces(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),name TEXT NOT NULL,description TEXT NOT NULL DEFAULT '',created TEXT NOT NULL);
    CREATE TABLE meetings(id TEXT PRIMARY KEY,workspace_id TEXT NOT NULL REFERENCES workspaces(id),title TEXT NOT NULL,description TEXT NOT NULL DEFAULT '',created TEXT NOT NULL,status TEXT NOT NULL DEFAULT '新建',audio_path TEXT,duration REAL,summary TEXT NOT NULL DEFAULT '',error TEXT,original_path TEXT);
    CREATE TABLE segments(id TEXT PRIMARY KEY,meeting_id TEXT NOT NULL REFERENCES meetings(id),start_ms INTEGER NOT NULL,end_ms INTEGER NOT NULL,speaker TEXT NOT NULL,text TEXT NOT NULL,original TEXT NOT NULL);
    INSERT INTO users VALUES('u','legacy-recording@example.test','hash','user','2026-01-01');
    INSERT INTO workspaces VALUES('w','u','旧工作区','','2026-01-01');
    INSERT INTO meetings VALUES('m','w','历史会议','','2026-01-01','已完成','legacy.mp3',120,'旧纪要',NULL,'legacy.wav');
    INSERT INTO segments VALUES('segment','m',0,1000,'发言人','旧转写','旧转写');
    """);c.commit();c.close();database.init();database.init()
    with database.db() as c:
        r=c.execute("SELECT * FROM recordings WHERE meeting_id='m'").fetchall();assert len(r)==1
        assert r[0]['id']=='m' and r[0]['audio_path']=='legacy.mp3' and r[0]['transcript_kind']=='final'
        assert c.execute("SELECT recording_id FROM segments WHERE id='segment'").fetchone()[0]=='m'
        assert c.execute("SELECT summary FROM meetings WHERE id='m'").fetchone()[0]=='旧纪要'
