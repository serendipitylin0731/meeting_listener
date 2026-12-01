"""Per-recording minutes and stable diarization-to-name assignments."""
import json,hashlib,re
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,Field
from .db import db
from .core import user,uid,now,meeting_wallet,refund
from .records import own_recording,recording_list,meeting_segments,mark_changed
from .summaries import summary_plan,generate_summary_text
from .ai_usage import reserve_ai,settle_ai,metered
router=APIRouter()
class SpeakerName(BaseModel):
    name:str=Field(min_length=1,max_length=80)
    reset_overrides:bool=False
    anchor_id: str | None = None
class SummaryText(BaseModel):text:str=Field(min_length=1,max_length=80000)

def fingerprint(segments):
    value=[tuple(s.get(k) for k in ('id','recording_id','recording_title','speaker_id','start_ms','end_ms','speaker','text')) for s in segments]
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def clean_summary(content):
    # Strip structured action objects left by older prompts; there is no task feature.
    return re.sub(r'```json\s*\{\s*"tasks".*?```','',content,flags=re.S|re.I).strip()

def recording_segments(c,rid,mid):return [s for s in meeting_segments(c,mid) if s['recording_id']==rid]

def detail(c,rid):
    r=c.execute('SELECT meeting_id FROM recordings WHERE id=?',(rid,)).fetchone()
    if not r:raise HTTPException(404,'录音不存在')
    result=next(r for r in recording_list(c,r['meeting_id']) if r['id']==rid);result['segments']=recording_segments(c,rid,result['meeting_id'])
    names={r['speaker_id']:r['name'] for r in c.execute('SELECT * FROM recording_speakers WHERE recording_id=?',(rid,))};groups={}
    for s in result['segments']:
        if not s['speaker_id']:continue
        key=s['speaker_id']
        if key not in groups:groups[key]={'id':key,'name':names.get(key,key.removeprefix('legacy:') if key.startswith('legacy:') else '发言人 '+key),'count':0,'start_ms':s['start_ms']}
        groups[key]['count']+=1
    result['speakers']=list(groups.values());return result

@router.get('/api/recordings/{rid}')
def get_recording(rid:str,u=Depends(user)):
    with db() as c:own_recording(c,rid,u['id']);return detail(c,rid)

@router.put('/api/recordings/{rid}/speakers/{speaker_id}')
def name_speaker(rid:str,speaker_id:str,d:SpeakerName,u=Depends(user)):
    name=d.name.strip()
    if not name:raise HTTPException(400,'请输入说话人名称')
    with db() as c:
        c.execute('BEGIN IMMEDIATE');r=own_recording(c,rid,u['id'])
        if not speaker_id or not c.execute('SELECT 1 FROM segments WHERE recording_id=? AND speaker_id=?',(rid,speaker_id)).fetchone():raise HTTPException(404,'声纹分组不存在')
        c.execute('INSERT INTO recording_speakers VALUES(?,?,?) ON CONFLICT(recording_id,speaker_id) DO UPDATE SET name=excluded.name',(rid,speaker_id,name))
        where='' if d.reset_overrides else ' AND (speaker_override=0 OR id=?)'
        params=(name,rid,speaker_id) if d.reset_overrides else (name,rid,speaker_id,d.anchor_id)
        changed=c.execute('UPDATE segments SET speaker=?,speaker_override=0 WHERE recording_id=? AND speaker_id=?'+where,params).rowcount
        c.execute('UPDATE recordings SET summary_stale=1 WHERE id=?',(rid,));mark_changed(c,r['meeting_id'])
    return {'ok':True,'updated':changed}

@router.post('/api/recordings/{rid}/summary')
async def generate_summary(rid:str,u=Depends(user)):
    with db() as c:
        c.execute('BEGIN IMMEDIATE');r=own_recording(c,rid,u['id']);mid=r['meeting_id']
        if r['status'] in ('录音中','处理中'):raise HTTPException(409,'请先结束录音或等待转写完成')
        segments=recording_segments(c,rid,mid);chunks,units=summary_plan(segments);source=fingerprint(segments)
        use=reserve_ai(c,meeting_wallet(c,mid,u['id']),units,'录音纪要：'+r['title'],u['id'])
    try:
        content,spent=await metered(generate_summary_text,chunks);content=clean_summary(content)
        with db() as c:
            c.execute('BEGIN IMMEDIATE');own_recording(c,rid,u['id'])
            if fingerprint(recording_segments(c,rid,mid))!=source:raise HTTPException(409,'逐字稿已更新，请重新生成')
            c.execute('UPDATE recordings SET summary=?,summary_stale=0 WHERE id=?',(content,rid));c.execute('INSERT INTO recording_summary_versions VALUES(?,?,?,?)',(uid(),rid,content,now()));settle_ai(c,use,spent)
    except Exception as error:
        with db() as c:refund(c,use)
        if isinstance(error,HTTPException):raise
        raise HTTPException(502,str(error)[:250])
    return {'summary':content}

@router.put('/api/recordings/{rid}/summary')
def save_summary(rid:str,d:SummaryText,u=Depends(user)):
    with db() as c:
        c.execute('BEGIN IMMEDIATE');own_recording(c,rid,u['id']);c.execute('UPDATE recordings SET summary=?,summary_stale=0 WHERE id=?',(d.text,rid));c.execute('INSERT INTO recording_summary_versions VALUES(?,?,?,?)',(uid(),rid,d.text,now()))
    return {'ok':True}

@router.get('/api/recordings/{rid}/summary/versions')
def summary_versions(rid:str,u=Depends(user)):
    with db() as c:own_recording(c,rid,u['id']);return [dict(r) for r in c.execute('SELECT * FROM recording_summary_versions WHERE recording_id=? ORDER BY rowid DESC',(rid,))]


class SelectedSpeakers(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    segment_ids: list[str] = Field(min_length=1, max_length=10000)


@router.patch('/api/recordings/{rid}/segments/speaker')
def assign_speaker(rid: str, selection: SelectedSpeakers, u=Depends(user)):
    name = selection.name.strip()
    if not name:
        raise HTTPException(400, '请输入说话人姓名')
    selected = set(selection.segment_ids)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        recording = own_recording(c, rid, u['id'])
        available = {row[0] for row in c.execute('SELECT id FROM segments WHERE recording_id=?', (rid,))}
        if not selected <= available:
            raise HTTPException(409, '所选发言已变更，请刷新逐字稿')
        c.executemany('UPDATE segments SET speaker=?,speaker_override=1 WHERE id=? AND recording_id=?',
                      [(name, segment, rid) for segment in selected])
        c.execute('UPDATE recordings SET summary_stale=1 WHERE id=?', (rid,))
        mark_changed(c, recording['meeting_id'])
    return {'updated': len(selected)}
