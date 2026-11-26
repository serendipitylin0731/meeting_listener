"""Meeting collections, individual recordings, tags, and safe moves/merges."""
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,Field
from .db import db
from .core import uid,now,user,own_meeting

router=APIRouter()
class Draft(BaseModel):
    title:str=Field(min_length=1,max_length=200)
    description:str=Field(default='',max_length=2000)
    organization_id:str|None=None
class RecordingEdit(BaseModel):
    title:str=Field(min_length=1,max_length=200)
    tags:list[str]=Field(default_factory=list,max_length=12)
class Target(BaseModel):target_meeting_id:str

def own_recording(c,rid,userid):
    r=c.execute('SELECT * FROM recordings WHERE id=?',(rid,)).fetchone()
    if not r:raise HTTPException(404,'录音不存在')
    own_meeting(c,r['meeting_id'],userid)
    return r

def default_container(c,userid):
    row=c.execute('SELECT id FROM workspaces WHERE user_id=? ORDER BY created,id LIMIT 1',(userid,)).fetchone()
    if row:return row['id']
    wid=uid();c.execute('INSERT INTO workspaces VALUES(?,?,?,?,?)',(wid,userid,'会议记录','',now()));return wid

def normalize_tags(tags):
    result=[]
    for value in tags:
        tag=value.strip().lstrip('#').strip().casefold()
        if not tag:continue
        if len(tag)>24 or any(ord(x)<32 for x in tag):raise HTTPException(400,'每个标签应在 24 个字符以内')
        if tag not in result:result.append(tag)
    if len(result)>12:raise HTTPException(400,'每条录音最多 12 个标签')
    return result

def recording_list(c,mid):
    result=[]
    for row in c.execute('SELECT * FROM recordings WHERE meeting_id=? ORDER BY created,id',(mid,)):
        r=dict(row);r['has_audio']=bool(r.pop('audio_path'));r.pop('original_path',None)
        r['tags']=[x['tag'] for x in c.execute('SELECT tag FROM recording_tags WHERE recording_id=? ORDER BY tag',(r['id'],))]
        r['segment_count']=c.execute('SELECT COUNT(*) FROM segments WHERE recording_id=?',(r['id'],)).fetchone()[0]
        result.append(r)
    return result

def meeting_segments(c,mid):
    return [dict(x) for x in c.execute("SELECT s.id,s.start_ms,s.end_ms,s.speaker,s.text,s.recording_id,COALESCE(r.title,'历史录音') recording_title FROM segments s LEFT JOIN recordings r ON r.id=s.recording_id WHERE s.meeting_id=? ORDER BY COALESCE(r.created,''),COALESCE(r.id,''),s.start_ms,s.rowid",(mid,))]

def sync_meeting(c,mid):
    m=c.execute('SELECT summary FROM meetings WHERE id=?',(mid,)).fetchone()
    if not m:return
    rs=c.execute('SELECT * FROM recordings WHERE meeting_id=? ORDER BY created,id',(mid,)).fetchall();states={r['status'] for r in rs}
    status=next((x for x in ('录音中','处理中','待转写') if x in states),None)
    if not status:
        if c.execute('SELECT 1 FROM segments WHERE meeting_id=? LIMIT 1',(mid,)).fetchone():status='已完成' if m['summary'] else '已转写'
        elif any('失败' in x for x in states):status='录音处理失败'
        else:status='新建'
    audio=next((r for r in rs if r['audio_path']),None)
    c.execute('UPDATE meetings SET status=?,audio_path=?,original_path=?,duration=? WHERE id=?',(status,audio['audio_path'] if audio else None,audio['original_path'] if audio else None,sum(r['duration'] or 0 for r in rs),mid))

def mark_changed(c,mid):
    c.execute('UPDATE meetings SET summary_stale=1 WHERE id=?',(mid,))
    c.execute("UPDATE proposals SET status='stale' WHERE meeting_id=? AND status='pending'",(mid,))
    sync_meeting(c,mid)

def ensure_idle(c,mid):
    if c.execute("SELECT 1 FROM recordings WHERE meeting_id=? AND status IN ('录音中','处理中')",(mid,)).fetchone() or c.execute("SELECT 1 FROM jobs WHERE meeting_id=? AND (status IN ('submitting','submitted') OR summary_state='queued')",(mid,)).fetchone():raise HTTPException(409,'会议有录音或纪要正在处理，请结束后再操作')

@router.get('/api/meetings')
def list_meetings(tag:str|None=None,organization_id:str|None=None,u=Depends(user)):
    with db() as c:
        from .organizations import wallet
        owner=wallet(c,u['id'],organization_id)
        data=[]
        for row in c.execute('SELECT m.* FROM meetings m JOIN workspaces w ON w.id=m.workspace_id WHERE w.user_id=? ORDER BY m.created DESC,m.id',(owner,)):
            m=dict(row);m.pop('audio_path',None);m.pop('original_path',None)
            m['tags']=[r[0] for r in c.execute('SELECT DISTINCT t.tag FROM recording_tags t JOIN recordings r ON r.id=t.recording_id WHERE r.meeting_id=? ORDER BY t.tag',(m['id'],))]
            m['recording_count']=c.execute('SELECT COUNT(*) FROM recordings WHERE meeting_id=?',(m['id'],)).fetchone()[0]
            if not tag or tag.strip().casefold() in m['tags']:data.append(m)
        return data

@router.post('/api/meetings')
def new_meeting(d:Draft,u=Depends(user)):
    with db() as c:
        from .organizations import wallet
        c.execute('BEGIN IMMEDIATE');mid=uid();wid=default_container(c,wallet(c,u['id'],d.organization_id))
        c.execute('INSERT INTO meetings(id,workspace_id,title,description,created) VALUES(?,?,?,?,?)',(mid,wid,d.title.strip(),d.description,now()))
    return {'id':mid}

@router.get('/api/tags')
def all_tags(organization_id:str|None=None,u=Depends(user)):
    from .organizations import wallet
    with db() as c:return [r[0] for r in c.execute('SELECT DISTINCT t.tag FROM recording_tags t JOIN recordings r ON r.id=t.recording_id JOIN meetings m ON m.id=r.meeting_id JOIN workspaces w ON w.id=m.workspace_id WHERE w.user_id=? ORDER BY t.tag',(wallet(c,u['id'],organization_id),))]

@router.post('/api/meetings/{mid}/recordings/live')
def new_live(mid:str,u=Depends(user)):
    with db() as c:
        c.execute('BEGIN IMMEDIATE');own_meeting(c,mid,u['id']);rid=uid()
        c.execute('INSERT INTO recordings(id,meeting_id,title,source_type,created) VALUES(?,?,?,?,?)',(rid,mid,'实时录入 '+now()[:16].replace('T',' '),'live',now()))
    return {'id':rid}

@router.put('/api/recordings/{rid}')
def edit_recording(rid:str,d:RecordingEdit,u=Depends(user)):
    tags=normalize_tags(d.tags)
    with db() as c:
        c.execute('BEGIN IMMEDIATE');r=own_recording(c,rid,u['id'])
        c.execute('UPDATE recordings SET title=? WHERE id=?',(d.title.strip(),rid));c.execute('DELETE FROM recording_tags WHERE recording_id=?',(rid,))
        c.executemany('INSERT INTO recording_tags VALUES(?,?)',[(rid,t) for t in tags])
    return {'ok':True,'tags':tags}

@router.post('/api/recordings/{rid}/move')
def move_recording(rid:str,d:Target,u=Depends(user)):
    with db() as c:
        c.execute('BEGIN IMMEDIATE');r=own_recording(c,rid,u['id']);target=own_meeting(c,d.target_meeting_id,u['id']);source=r['meeting_id']
        if source==target['id']:raise HTTPException(400,'请选择另一场会议')
        if c.execute('SELECT user_id FROM workspaces WHERE id=?',(target['workspace_id'],)).fetchone()[0]!=c.execute('SELECT w.user_id FROM workspaces w JOIN meetings m ON m.workspace_id=w.id WHERE m.id=?',(source,)).fetchone()[0]:raise HTTPException(409,'个人与企业录音不能相互移动')
        ensure_idle(c,source);ensure_idle(c,target['id'])
        sids=[x[0][:8] for x in c.execute('SELECT id FROM segments WHERE recording_id=?',(rid,))]
        c.execute('UPDATE recordings SET meeting_id=? WHERE id=?',(target['id'],rid));c.execute('UPDATE segments SET meeting_id=? WHERE recording_id=?',(target['id'],rid));c.execute('UPDATE jobs SET meeting_id=? WHERE recording_id=?',(target['id'],rid))
        for sid in sids:c.execute('UPDATE tasks SET meeting_id=? WHERE meeting_id=? AND source=?',(target['id'],source,sid))
        mark_changed(c,source);mark_changed(c,target['id'])
    return {'ok':True,'meeting_id':target['id']}

@router.post('/api/meetings/{mid}/merge')
def merge_meeting(mid:str,d:Target,u=Depends(user)):
    with db() as c:
        c.execute('BEGIN IMMEDIATE');source=own_meeting(c,mid,u['id']);target=own_meeting(c,d.target_meeting_id,u['id'])
        if mid==target['id']:raise HTTPException(400,'不能合并到自身')
        if c.execute('SELECT user_id FROM workspaces WHERE id=?',(source['workspace_id'],)).fetchone()[0]!=c.execute('SELECT user_id FROM workspaces WHERE id=?',(target['workspace_id'],)).fetchone()[0]:raise HTTPException(409,'个人与企业会议不能相互合并')
        ensure_idle(c,mid);ensure_idle(c,target['id'])
        for table in ('recordings','segments','tasks','summary_versions','jobs'):c.execute(f'UPDATE {table} SET meeting_id=? WHERE meeting_id=?',(target['id'],mid))
        c.execute('UPDATE threads SET meeting_id=?,workspace_id=? WHERE meeting_id=?',(target['id'],target['workspace_id'],mid))
        c.execute("UPDATE proposals SET meeting_id=?,status=CASE WHEN status='pending' THEN 'stale' ELSE status END WHERE meeting_id=?",(target['id'],mid))
        if source['summary']:
            merged=(target['summary']+'\n\n---\n\n' if target['summary'] else '')+'## 合并自：'+source['title']+'\n\n'+source['summary']
            c.execute('UPDATE meetings SET summary=? WHERE id=?',(merged,target['id']));c.execute('INSERT INTO summary_versions VALUES(?,?,?,?)',(uid(),target['id'],merged,now()))
        c.execute('DELETE FROM meetings WHERE id=?',(mid,));mark_changed(c,target['id'])
    return {'ok':True,'meeting_id':target['id']}

@router.get('/api/meetings/{mid}/threads')
def meeting_threads(mid:str,u=Depends(user)):
    with db() as c:
        own_meeting(c,mid,u['id']);return [dict(x) for x in c.execute('SELECT * FROM threads WHERE meeting_id=? AND (creator_id=? OR creator_id IS NULL) ORDER BY created DESC',(mid,u['id']))]

@router.post('/api/meetings/{mid}/threads')
def meeting_new_thread(mid:str,d:Draft,u=Depends(user)):
    with db() as c:
        m=own_meeting(c,mid,u['id']);tid=uid();c.execute('INSERT INTO threads(id,workspace_id,title,meeting_id,created,creator_id) VALUES(?,?,?,?,?,?)',(tid,m['workspace_id'],d.title,mid,now(),u['id']))
    return {'id':tid}
