"""Separate enterprise recording collections and shared billing accounts."""
import hashlib,secrets
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,Field
from .db import db
from .core import uid,now,expiry,user,hashed
router=APIRouter()
class OrganizationDraft(BaseModel):name:str=Field(min_length=1,max_length=80)
class InviteCode(BaseModel):token:str=Field(min_length=20,max_length=200)

def member(c,oid,userid,admin=False):
    row=c.execute('SELECT o.*,m.role FROM organizations o JOIN organization_members m ON m.organization_id=o.id WHERE o.id=? AND m.user_id=?',(oid,userid)).fetchone()
    if not row:raise HTTPException(404,'企业不存在或你未加入')
    if admin and row['role'] not in ('owner','admin'):raise HTTPException(403,'仅企业管理员可操作')
    if row['role']=='member':
        from .subscriptions import seat_limit
        permitted=[r[0] for r in c.execute("SELECT user_id FROM organization_members WHERE organization_id=? ORDER BY CASE WHEN role='owner' THEN 0 ELSE 1 END,created,user_id LIMIT ?",(oid,seat_limit(c,row['wallet_user_id'])))]
        if userid not in permitted:raise HTTPException(403,'企业订阅席位不足，请联系管理员')
    return dict(row)

def wallet(c,userid,oid=None,admin=False):return member(c,oid,userid,admin)['wallet_user_id'] if oid else userid

def meeting_wallet(c,mid,userid):
    from .core import own_meeting
    m=own_meeting(c,mid,userid)
    return c.execute('SELECT user_id FROM workspaces WHERE id=?',(m['workspace_id'],)).fetchone()[0]

def visible(o):return {k:o[k] for k in ('id','name','owner_id','role','created')}

@router.get('/api/organizations')
def organizations(u=Depends(user)):
    with db() as c:return [visible(dict(r)) for r in c.execute('SELECT o.*,m.role FROM organizations o JOIN organization_members m ON m.organization_id=o.id WHERE m.user_id=? ORDER BY o.created',(u['id'],))]

@router.post('/api/organizations')
def create(d:OrganizationDraft,u=Depends(user)):
    name=d.name.strip()
    if not name:raise HTTPException(400,'请输入企业名称')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute('SELECT COUNT(*) FROM organizations WHERE owner_id=?',(u['id'],)).fetchone()[0]>=10:raise HTTPException(400,'最多创建 10 家企业')
        oid=uid();principal=uid();wid=uid()
        c.execute('INSERT INTO users VALUES(?,?,?,?,?)',(principal,principal+'@wallet.evidenceflow.invalid',hashed(secrets.token_urlsafe(48)),name,now()))
        c.execute('INSERT INTO workspaces VALUES(?,?,?,?,?)',(wid,principal,name,'企业共享录音',now()))
        c.execute('INSERT INTO organizations VALUES(?,?,?,?,?,?)',(oid,name,u['id'],principal,wid,now()))
        c.execute('INSERT INTO organization_members VALUES(?,?,?,?)',(oid,u['id'],'owner',now()))
    return {'id':oid}

@router.get('/api/organizations/{oid}/members')
def members(oid:str,u=Depends(user)):
    with db() as c:
        member(c,oid,u['id'])
        return [dict(r) for r in c.execute('SELECT u.id,u.name,m.role,m.created FROM organization_members m JOIN users u ON u.id=m.user_id WHERE m.organization_id=? ORDER BY m.created',(oid,))]

@router.post('/api/organizations/{oid}/invites')
def invite(oid:str,u=Depends(user)):
    with db() as c:
        c.execute('BEGIN IMMEDIATE');o=member(c,oid,u['id'],True)
        from .subscriptions import seat_limit
        limit=seat_limit(c,o['wallet_user_id'])
        if c.execute('SELECT COUNT(*) FROM organization_members WHERE organization_id=?',(oid,)).fetchone()[0]>=limit:raise HTTPException(400,'成员席位已满，请升级企业订阅')
        token=secrets.token_urlsafe(32);c.execute('INSERT INTO organization_invites VALUES(?,?,?,?,?,?,?)',(uid(),oid,hashlib.sha256(token.encode()).hexdigest(),expiry(3),u['id'],None,now()))
    return {'token':token,'expires_in_days':3}

@router.post('/api/organizations/join')
def join(d:InviteCode,u=Depends(user)):
    with db() as c:
        c.execute('BEGIN IMMEDIATE');inv=c.execute('SELECT * FROM organization_invites WHERE token_hash=? AND expires>? AND used_by IS NULL',(hashlib.sha256(d.token.strip().encode()).hexdigest(),now())).fetchone()
        if not inv:raise HTTPException(400,'邀请码无效或已使用')
        oid=inv['organization_id'];o=c.execute('SELECT * FROM organizations WHERE id=?',(oid,)).fetchone()
        if c.execute('SELECT 1 FROM organization_members WHERE organization_id=? AND user_id=?',(oid,u['id'])).fetchone():raise HTTPException(409,'你已加入该企业')
        from .subscriptions import seat_limit
        if c.execute('SELECT COUNT(*) FROM organization_members WHERE organization_id=?',(oid,)).fetchone()[0]>=seat_limit(c,o['wallet_user_id']):raise HTTPException(400,'企业成员席位已满')
        c.execute('INSERT INTO organization_members VALUES(?,?,?,?)',(oid,u['id'],'member',now()));c.execute('UPDATE organization_invites SET used_by=? WHERE id=?',(u['id'],inv['id']))
    return {'id':oid}

@router.delete('/api/organizations/{oid}/members/{userid}')
def remove(oid:str,userid:str,u=Depends(user)):
    with db() as c:
        c.execute('BEGIN IMMEDIATE');o=member(c,oid,u['id'])
        if userid==o['owner_id']:raise HTTPException(400,'企业创建者不能退出')
        if userid!=u['id'] and o['role'] not in ('owner','admin'):raise HTTPException(403,'仅管理员可移除成员')
        c.execute('DELETE FROM organization_members WHERE organization_id=? AND user_id=?',(oid,userid))
    return {'ok':True}
