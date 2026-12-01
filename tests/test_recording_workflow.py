import io
from zipfile import ZipFile
from xml.etree import ElementTree

from fastapi.testclient import TestClient
from test_app import client, register
from test_details_sharing_admin import setup_meeting
from app.main import app
from app.db import DATA, db


def test_copy_is_independent_and_keeps_citations_and_files(client):
    _, mid, (rid, _), ids = setup_meeting(client,'copy')
    target = client.post('/api/meetings',json={'title':'副本会议'}).json()['id']
    source = f'/api/recordings/{rid}'
    audio = DATA/'audio'/(rid+'.mp3')
    original = DATA/'original'/(rid+'.wav')
    audio.write_bytes(b'audio payload')
    original.write_bytes(b'original payload')
    with db() as c:
        c.execute('UPDATE recordings SET audio_path=?,original_path=? WHERE id=?',(audio.name,original.name,rid))
    client.put(source,json={'title':'讨论 A','tags':['验收']})
    client.put(source+'/speakers/1',json={'name':'甲'})
    client.put(source+'/summary',json={'text':'预算 ['+ids[0][:8]+' 0秒]'})
    assert client.post(source+'/copy',json={'target_meeting_id':mid}).status_code==400
    with TestClient(app) as peer:
        register(peer,'copy-private@example.test')
        private = peer.post('/api/meetings',json={'title':'他人会议'}).json()['id']
        assert client.post(source+'/copy',json={'target_meeting_id':private}).status_code==404
        assert peer.post(source+'/copy',json={'target_meeting_id':private}).status_code==404
    new_id=client.post(source+'/copy',json={'target_meeting_id':target}).json()['id']
    copy=client.get('/api/recordings/'+new_id).json()
    assert copy['tags']==['验收'] and copy['speakers'][0]['name']=='甲'
    assert copy['segments'][0]['id']!=ids[0]
    assert copy['segments'][0]['id'][:8] in copy['summary'] and ids[0][:8] not in copy['summary']
    assert client.delete(source).status_code==200
    assert client.get('/api/recordings/'+new_id+'/audio').content==b'audio payload'
    with db() as c:
        path=c.execute('SELECT original_path FROM recordings WHERE id=?',(new_id,)).fetchone()[0]
        assert (DATA/'original'/path).read_bytes()==b'original payload'


def test_selection_atomic_and_group_overrides(client):
    _, _, (rid,_), ids = setup_meeting(client,'selection')
    base=f'/api/recordings/{rid}'
    selected=base+'/segments/speaker'
    assert client.patch(selected,json={'name':'甲','segment_ids':[ids[0],ids[3]]}).status_code==409
    assert client.get(base).json()['segments'][0]['speaker']=='发言人 1'
    assert client.patch(selected,json={'name':'甲','segment_ids':[ids[0],ids[2]]}).json()['updated']==2
    assert client.put(base+'/speakers/1',json={'name':'乙','anchor_id':ids[0]}).json()['updated']==2
    assert [s['speaker'] for s in client.get(base).json()['segments']]==['乙','乙','甲']


def test_download_word_markdown_and_share_access(client):
    _,mid,rs,ids=setup_meeting(client,'export')
    body='## 结论\n甲 & 乙 ['+ids[0][:8]+' 50秒50秒]'
    for base in [f'/api/recordings/{rs[0]}',f'/api/meetings/{mid}']:
        client.put(base+'/summary',json={'text':body})
        result=client.get(base+'/summary/export/md')
        assert result.status_code==200 and '甲 & 乙 [录音0 00:00]' in result.text
        assert result.headers['Content-Disposition'].startswith('attachment;')
        doc=client.get(base+'/summary/export/docx')
        with ZipFile(io.BytesIO(doc.content)) as z:
            assert z.testzip() is None
            xml=ElementTree.fromstring(z.read('word/document.xml'))
            assert '甲 & 乙 [录音0 00:00]' in ''.join(xml.itertext())
    share=client.post(f'/api/meetings/{mid}/shares',json={}).json()
    with TestClient(app) as guest:
        guest.post('/api/shares/redeem',json={'code':share['code']})
        url=f'/api/shared/{share["id"]}/summary/export/md'
        assert guest.get(url,params={'recording_id':rs[0]}).status_code==200
        assert guest.get(url,params={'recording_id':'foreign'}).status_code==404
        client.delete(f'/api/meetings/{mid}/shares/{share["id"]}')
        assert guest.get(url).status_code==404
