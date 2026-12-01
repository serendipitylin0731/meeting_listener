"""Read-only, revocable meeting capabilities, valid for at most 14 days."""
import secrets,hashlib,time
from collections import defaultdict,deque
from datetime import datetime,timedelta
from fastapi import APIRouter,Depends,HTTPException,Request,Response
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field
from .core import user,own_meeting,uid,now
from .db import db,DATA
from .records import recording_list,meeting_segments
router=APIRouter()
class ShareDraft(BaseModel):hours:int=Field(default=168,ge=1,le=336)
class Redeem(BaseModel):code:str=Field(min_length=16,max_length=64)
_failures=defaultdict(deque)

def digest(value):return hashlib.sha256(value.encode()).hexdigest()
def share_for(c,request,sid):
    token=request.cookies.get('ef_share','')
    r=c.execute('SELECT s.* FROM share_sessions t JOIN meeting_shares s ON s.id=t.share_id WHERE t.id=? AND t.expires>? AND s.expires>? AND s.revoked=0 AND s.id=?',(digest(token),now(),now(),sid)).fetchone()
    if not r:raise HTTPException(404,'分享已失效，请重新获取分享码')
    return r

def public_meeting(c,mid,rid=None):
    m=c.execute('SELECT id,title,description,created,status,summary,summary_stale FROM meetings WHERE id=?',(mid,)).fetchone()
    if not m:raise HTTPException(404,'会议不存在')
    # A direct recording share must not include its parent meeting's metadata.
    data={} if rid else dict(m)
    data['segments']=meeting_segments(c,mid,rid)
    allowed=('id','title','created','source_type','status','duration','summary','summary_stale','transcript_kind','tags','has_audio','segment_count')
    data['recordings']=[{k:r[k] for k in allowed} for r in recording_list(c,mid,rid)]
    return data

@router.post('/api/meetings/{mid}/shares')
def create_share(mid:str,d:ShareDraft,u=Depends(user)):
    alphabet='ABCDEFGHJKLMNPQRSTUVWXYZ23456789';raw=''.join(secrets.choice(alphabet) for _ in range(16));code='-'.join(raw[i:i+4] for i in range(0,16,4));expires=(datetime.fromisoformat(now())+timedelta(hours=d.hours)).isoformat();sid=uid()
    with db() as c:
        c.execute('BEGIN IMMEDIATE');own_meeting(c,mid,u['id'])
        if c.execute('SELECT COUNT(*) FROM meeting_shares WHERE meeting_id=? AND revoked=0 AND expires>?',(mid,now())).fetchone()[0]>=20:raise HTTPException(400,'有效分享码已达 20 个，请先撤销旧分享')
        c.execute('INSERT INTO meeting_shares VALUES(?,?,?,?,?,0)',(sid,mid,digest(raw),now(),expires))
    return {'id':sid,'code':code,'expires':expires}

@router.get('/api/meetings/{mid}/shares')
def shares(mid:str,u=Depends(user)):
    with db() as c:
        own_meeting(c,mid,u['id']);return [dict(r) for r in c.execute('SELECT id,created,expires,revoked FROM meeting_shares WHERE meeting_id=? ORDER BY created DESC',(mid,))]

@router.delete('/api/meetings/{mid}/shares/{sid}')
def revoke(mid:str,sid:str,u=Depends(user)):
    with db() as c:
        c.execute('BEGIN IMMEDIATE');own_meeting(c,mid,u['id']);c.execute('UPDATE meeting_shares SET revoked=1 WHERE id=? AND meeting_id=?',(sid,mid));c.execute('DELETE FROM share_sessions WHERE share_id=?',(sid,))
    return {'ok':True}

@router.post('/api/shares/redeem')
def redeem(d:Redeem,request:Request,response:Response):
    key=(request.client.host if request.client else 'unknown');clock=time.monotonic();failures=_failures[key]
    while failures and failures[0]<clock-300:failures.popleft()
    if len(failures)>=12:raise HTTPException(429,'尝试过于频繁，请稍后再试',headers={'Retry-After':'300'})
    raw=d.code.strip().replace('-','').replace(' ','').upper()
    with db() as c:
        share=c.execute('SELECT * FROM meeting_shares WHERE code_hash=? AND revoked=0 AND expires>?',(digest(raw),now())).fetchone()
        if not share:
            failures.append(clock)
            if len(_failures)>10000:
                for ip in list(_failures):
                    if not _failures[ip] or _failures[ip][-1]<clock-300:_failures.pop(ip,None)
            raise HTTPException(404,'分享码无效或已过期')
        token=secrets.token_urlsafe(32);c.execute('INSERT INTO share_sessions VALUES(?,?,?)',(digest(token),share['id'],share['expires']))
    import os
    response.set_cookie('ef_share',token,httponly=True,secure=os.getenv('COOKIE_SECURE','false').lower()=='true',samesite='lax',path='/api/shared/'+share['id'],max_age=max(1,int((datetime.fromisoformat(share['expires'])-datetime.fromisoformat(now())).total_seconds())))
    response.headers['Cache-Control']='no-store'
    return {'id':share['id'],'expires':share['expires'],'meeting_id':share['meeting_id']}

@router.get('/api/shared/{sid}/meeting')
def shared_meeting(sid:str,request:Request,response:Response):
    with db() as c:s=share_for(c,request,sid);data=public_meeting(c,s['meeting_id']);data['share_expires']=s['expires']
    response.headers['Cache-Control']='no-store';return data

@router.get('/api/shared/{sid}/recordings/{rid}/audio')
def shared_audio(sid:str,rid:str,request:Request):
    with db() as c:
        s=share_for(c,request,sid);r=c.execute('SELECT audio_path FROM recordings WHERE id=? AND meeting_id=?',(rid,s['meeting_id'])).fetchone()
        if not r or not r['audio_path']:raise HTTPException(404,'录音不存在')
        path=DATA/'audio'/r['audio_path']
        if not path.is_file():raise HTTPException(404,'录音不存在')
    return FileResponse(path,media_type='audio/mpeg',headers={'Cache-Control':'no-store'})
