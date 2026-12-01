import base64
from uuid import uuid4

from fastapi.testclient import TestClient
from test_app import app, client, db, register

from app.core import now
from app.db import DATA, init


def test_profile_and_first_login(client):
    me = register(client, 'profile-social@example.test')
    internal = me
    me = client.get('/api/me').json()['uid']
    assert len(me) == 8 and me.isascii() and me.isdigit() and me != internal
    assert client.get('/api/me').json()['show_plans']
    assert len(client.get('/api/billing').json()['plans']) >= 12
    client.post('/api/me/billing-welcome')
    rgb = base64.b64encode(bytes([25,120,200]) * (96*96)).decode()
    profile = client.patch('/api/me/profile',json={'name':'  新昵称  ','avatar_rgb':rgb}).json()
    assert profile['name'] == '新昵称' and profile['uid'] == me
    path = f'/api/profiles/{me}/avatar'
    assert client.get(path).content.startswith(b'\x89PNG')
    assert client.patch('/api/me/profile',json={'name':'坏数据','avatar_rgb':'not rgb'}).status_code == 400
    client.post('/api/logout')
    assert client.get(path).status_code == 401
    client.post('/api/login', json={'email':'profile-social@example.test','password':'long-test-password'})
    init()
    saved = client.get('/api/me').json()
    assert saved['uid'] == me and saved['avatar_version'] == profile['avatar_version']
    assert saved['name'] == '新昵称' and not saved['show_plans']
    assert client.patch('/api/me/profile',json={'name':'昵称','avatar_rgb':''}).status_code == 200
    assert client.get(path).status_code == 404


def test_mutual_contacts_direct_messages_and_scoped_shares(client):
    a = register(client,'social-a@example.test')
    with TestClient(app) as friend, TestClient(app) as stranger:
        b = register(friend,'social-b@example.test')
        register(stranger,'social-c@example.test')
        legacy = f'/api/friends/{b}'
        a = client.get('/api/me').json()['uid']
        b = friend.get('/api/me').json()['uid']
        assert a != b
        path = f'/api/friends/{b}'
        inbox = f'/api/friends/{a}'
        text = {'kind':'text','text':'字'*999+'🎧','request_key':str(uuid4())}
        assert client.post(path+'/messages',json=text).status_code == 404
        assert client.post(f'/api/friends/{a}/request').status_code == 400
        assert client.post(path+'/request').is_success and client.post(path+'/request').is_success
        assert friend.get('/api/friends').json()['incoming'][0]['uid'] == a
        assert client.post(path+'/accept').status_code == 403
        assert client.post(path+'/messages',json=text).status_code == 403
        assert friend.post(inbox+'/accept').is_success
        assert client.get(legacy+'/messages').is_success
        assert client.get('/api/friends').json()['friends'][0]['uid'] == b
        start = client.post(path+'/messages',json=text).json()['id']
        assert client.post(path+'/messages',json=text).json()['id'] == start
        assert client.post(path+'/messages',json={**text,'text':'changed'}).status_code == 409
        assert client.post(path+'/messages',json={**text,'text':'字'*1001}).status_code == 422
        assert client.post(path+'/messages',json={**text,'file':'other'}).status_code == 422
        assert friend.post(inbox+'/messages',files={'file':('file.txt',b'data')}).status_code == 422
        assert friend.post(inbox+'/messages',json={'kind':'file','request_key':str(uuid4())}).status_code == 422
        reply = friend.post(inbox+'/messages',json={**text,'text':'收到','request_key':str(uuid4())}).json()['id']
        assert [m['id'] for m in client.get(path+'/messages',params={'after':start}).json()] == [reply]
        assert [m['id'] for m in friend.get(inbox+'/messages',params={'before':reply}).json()] == [start]
        assert stranger.get(path+'/messages').status_code == 404
        mid = client.post('/api/meetings',json={'title':'整场会议'}).json()['id']
        recordings = [client.post(f'/api/meetings/{mid}/recordings/live').json()['id'] for _ in range(2)]
        for i, rid in enumerate(recordings):
            name = rid+'.mp3'
            (DATA/'audio'/name).write_bytes(b'audio-'+bytes([65+i]))
            with db() as c:
                c.execute('UPDATE recordings SET audio_path=?,summary=? WHERE id=?',(name,f'纪要{i}',rid))
                c.execute('INSERT INTO segments(id,meeting_id,recording_id,start_ms,end_ms,speaker,text,original) VALUES(?,?,?,?,?,?,?,?)',
                          (uuid4().hex,mid,rid,0,500,'甲',f'发言{i}','原文'))
        one,two = recordings
        def share(kind,rid):
            return {'kind':kind,'resource_id':rid,'request_key':str(uuid4())}
        assert friend.post(inbox+'/messages',json=share('meeting',mid)).status_code == 404
        sid = client.post(path+'/messages',json=share('recording',one)).json()['id']
        partial = f'/api/friend-shares/{sid}'
        data = friend.get(partial+'/meeting').json()
        assert data['only_recording'] == one and [r['id'] for r in data['recordings']] == [one]
        assert [s['text'] for s in data['segments']] == ['发言0']
        assert '整场会议' not in str(data) and '纪要1' not in str(data)
        assert friend.get(partial+f'/recordings/{one}/audio').content == b'audio-A'
        assert friend.get(partial+f'/recordings/{two}/audio').status_code == 404
        assert friend.get(partial+'/summary/export/md',params={'recording_id':two}).status_code == 404
        assert friend.get(partial+'/summary/export/md').text == '纪要0'
        assert friend.get(f'/api/meetings/{mid}').status_code == 404
        assert stranger.get(partial+'/meeting').status_code == 404
        entire = client.post(path+'/messages',json=share('meeting',mid)).json()['id']
        whole = f'/api/friend-shares/{entire}/meeting'
        assert len(friend.get(whole).json()['recordings']) == 2
        assert client.delete(path).is_success
        assert friend.get(whole).status_code == friend.get(partial+f'/recordings/{one}/audio').status_code == 404
        client.post(path+'/request');friend.post(inbox+'/accept')
        assert friend.get(inbox+'/messages').json() == [] and friend.get(whole).status_code == 404
