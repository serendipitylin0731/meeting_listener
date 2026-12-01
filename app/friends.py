"""Mutual contacts, direct text messages and recipient-bound read-only shares."""
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from .core import now, own_meeting, resolve_uid, user
from .db import DATA, db
from .records import meeting_segments, own_recording
from .sharing import public_meeting
from .summary_export import Format, download

router = APIRouter()


class Message(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_key: UUID


class TextMessage(Message):
    kind: Literal['text']
    text: str = Field(min_length=1, max_length=1000)


class ResourceMessage(Message):
    kind: Literal['meeting', 'recording']
    resource_id: str = Field(pattern=r'^[a-f0-9]{32}$')


MessageDraft = Annotated[TextMessage | ResourceMessage, Field(discriminator='kind')]


def relationship(c, me, peer):
    row = c.execute('''SELECT f.* FROM friendships f JOIN users u ON u.id=? AND u.disabled=0
                       WHERE low_uid=? AND high_uid=?''', (peer, *sorted((me, peer)))).fetchone()
    if not row:
        raise HTTPException(404, '好友关系不存在')
    return row


def conversation(c, me, peer):
    row = relationship(c, me, peer)
    if not row['accepted']:
        raise HTTPException(403, '请先通过好友申请')
    return row['id']


@router.get('/api/friends')
def contacts(previous_uid: str | None = Query(None, pattern=r'^[0-9]{8}$'), u=Depends(user)):
    me = u['id']
    groups = {'friends': [], 'incoming': [], 'outgoing': []}
    with db() as c:
        result = c.execute('''SELECT u.id,CAST(n.number AS TEXT) uid,u.name,a.version avatar_version,f.accepted,f.requester
            FROM friendships f JOIN users u ON u.id=CASE WHEN low_uid=? THEN high_uid ELSE low_uid END
            JOIN user_numbers n ON n.user_id=u.id
            LEFT JOIN user_avatars a ON a.user_id=u.id
            WHERE (low_uid=? OR high_uid=?) AND u.disabled=0 ORDER BY u.name,u.id''', (me,me,me))
        for row in result:
            group = 'friends' if row['accepted'] else 'outgoing' if row['requester'] == me else 'incoming'
            groups[group].append({key: row[key] for key in ('id','uid','name','avatar_version')})
        if previous_uid:
            old = c.execute('SELECT user_id FROM retired_user_numbers WHERE number=?', (previous_uid,)).fetchone()
            groups['selected_uid'] = next((f['uid'] for f in groups['friends'] if old and f['id'] == old[0]), None)
    return groups


@router.post('/api/friends/{peer}/request')
def request_friend(peer: str, u=Depends(user)):
    me = u['id']
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        peer = resolve_uid(c, peer)
        if peer == me:
            raise HTTPException(400, '不能添加自己为好友')
        if not c.execute("SELECT 1 FROM users WHERE id=? AND disabled=0 AND email NOT LIKE '%@wallet.evidenceflow.invalid'", (peer,)).fetchone():
            raise HTTPException(404, '未找到该 UID')
        c.execute('INSERT OR IGNORE INTO friendships(low_uid,high_uid,requester) VALUES(?,?,?)', (*sorted((me,peer)),me))
        row = relationship(c, me, peer)
        if row['accepted']:
            raise HTTPException(409, '你们已经是好友')
        if row['requester'] != me:
            raise HTTPException(409, '对方已申请，请在收到的申请中确认')
    return {'ok': True}


@router.post('/api/friends/{peer}/accept')
def accept_friend(peer: str, u=Depends(user)):
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        peer = resolve_uid(c, peer)
        row = relationship(c, u['id'], peer)
        if row['requester'] != peer:
            raise HTTPException(403, '仅接收方可以接受申请')
        c.execute('UPDATE friendships SET accepted=1 WHERE id=?', (row['id'],))
    return {'ok': True}


@router.delete('/api/friends/{peer}')
def remove_friend(peer: str, pending: bool | None = None, u=Depends(user)):
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        row = relationship(c,u['id'],resolve_uid(c,peer))
        if pending is not None and pending == bool(row['accepted']):
            raise HTTPException(409, '好友状态已更新，请重试')
        c.execute('DELETE FROM friendships WHERE id=?', (row['id'],))
    return {'ok': True}


@router.post('/api/friends/{peer}/messages')
def send_message(peer: str, d: MessageDraft, u=Depends(user)):
    me, key = u['id'], str(d.request_key)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        fid = conversation(c,me,resolve_uid(c,peer))
        rid = None if d.kind == 'text' else d.resource_id
        prior = c.execute('SELECT * FROM friend_messages WHERE friendship_id=? AND sender=? AND request_key=?',
                          (fid,me,key)).fetchone()
        if prior:
            if prior['kind'] != d.kind or prior['resource_id'] != rid or (d.kind == 'text' and prior['body'] != d.text.strip()):
                raise HTTPException(409,'消息编号已使用')
            return {'id': prior['id']}
        if d.kind == 'text':
            body = d.text.strip()
            if not body or any(ord(ch) < 32 and ch not in '\n\r\t' for ch in body):
                raise HTTPException(400,'请输入 1 至 1000 字的纯文本')
        else:
            resource = own_meeting(c,rid,me) if d.kind == 'meeting' else own_recording(c,rid,me)
            body = resource['title'] or rid[:8]
        result = c.execute('INSERT INTO friend_messages(friendship_id,sender,request_key,kind,body,resource_id,created) VALUES(?,?,?,?,?,?,?)',
                           (fid,me,key,d.kind,body,rid,now()))
        return {'id': result.lastrowid}


@router.get('/api/friends/{peer}/messages')
def messages(peer: str, before: int | None = Query(None,gt=0), after: int | None = Query(None,ge=0), u=Depends(user)):
    if before is not None and after is not None:
        raise HTTPException(400, '分页方向无效')
    with db() as c:
        c.execute('BEGIN')
        fid = conversation(c,u['id'],resolve_uid(c,peer))
        query = 'SELECT id,sender,kind,body,created FROM friend_messages WHERE friendship_id=?'
        if after is not None:
            rows = c.execute(query+' AND id>? ORDER BY id LIMIT 50', (fid,after)).fetchall()
        else:
            condition, params = (' AND id<?',(fid,before)) if before is not None else ('',(fid,))
            rows = c.execute(query+condition+' ORDER BY id DESC LIMIT 50',params).fetchall()[::-1]
        return [dict(row) for row in rows]


def shared_scope(c, message, viewer):
    row = c.execute('''SELECT m.* FROM friend_messages m JOIN friendships f ON m.friendship_id=f.id
        JOIN users sender ON sender.id=m.sender AND sender.disabled=0
        WHERE m.id=? AND f.accepted=1 AND ? IN(f.low_uid,f.high_uid) AND m.kind IN ('meeting','recording')''',
                    (message,viewer)).fetchone()
    if not row:
        raise HTTPException(404, '分享不存在或已失效')
    if row['kind'] == 'meeting':
        return own_meeting(c,row['resource_id'],row['sender'])['id'], None
    recording = own_recording(c,row['resource_id'],row['sender'])
    return recording['meeting_id'], recording['id']


def allowed_recording(c, mid, only, rid):
    if only and rid != only:
        raise HTTPException(404,'录音不存在')
    r = c.execute('SELECT * FROM recordings WHERE meeting_id=? AND id=?', (mid,rid)).fetchone()
    if not r:
        raise HTTPException(404,'录音不存在')
    return r


@router.get('/api/friend-shares/{message}/meeting')
def shared_content(message: int, response: Response, u=Depends(user)):
    with db() as c:
        c.execute('BEGIN')
        mid, only = shared_scope(c,message,u['id'])
        response.headers['Cache-Control'] = 'private, no-store'
        return {**public_meeting(c,mid,only), 'only_recording': only}


@router.get('/api/friend-shares/{message}/recordings/{rid}/audio')
def shared_audio(message: int, rid: str, u=Depends(user)):
    with db() as c:
        c.execute('BEGIN')
        mid, only = shared_scope(c,message,u['id'])
        name = allowed_recording(c,mid,only,rid)['audio_path']
        if not name or not (DATA/'audio'/name).is_file():
            raise HTTPException(404, '录音不存在')
    return FileResponse(DATA/'audio'/name, media_type='audio/mpeg', headers={'Cache-Control':'private, no-store'})


@router.get('/api/friend-shares/{message}/summary/export/{fmt}')
def shared_export(message: int, fmt: Format, recording_id: str | None = None, u=Depends(user)):
    with db() as c:
        c.execute('BEGIN')
        mid, only = shared_scope(c,message,u['id'])
        rid = recording_id or only
        if rid:
            record = allowed_recording(c,mid,only,rid)
        else:
            record = c.execute('SELECT * FROM meetings WHERE id=?',(mid,)).fetchone()
        return download(record,meeting_segments(c,mid,rid),fmt)
