"""Explicit, audited developer operations. Roles are granted offline only."""
import json
from decimal import Decimal
from fastapi import APIRouter,Depends,HTTPException,Response
from pydantic import BaseModel,Field
from .db import db
from .core import developer,uid,now,expiry,hashed,balance,is_unlimited
from .provider_balances import provider_balances
from .catalog import PERPETUAL_EXPIRY,TOKENS_PER_POINT,PLANS
router=APIRouter()
class Grant(BaseModel):
    request_key:str=Field(min_length=16,max_length=80)
    minutes:Decimal=Field(default=0,ge=0,le=1000000,multiple_of=Decimal('0.5'))
    points:Decimal=Field(default=0,ge=0,le=1000000,decimal_places=3)
    reason:str=Field(default='开发者发放',min_length=1,max_length=200)
class UserEdit(BaseModel):
    name:str|None=Field(default=None,min_length=1,max_length=80)
    disabled:bool|None=None
class ResetPassword(BaseModel):password:str=Field(min_length=8,max_length=128)

def target(c,userid):
    row=c.execute("SELECT * FROM users WHERE id=? AND email NOT LIKE '%@wallet.evidenceflow.invalid'",(userid,)).fetchone()
    if not row:raise HTTPException(404,'用户不存在')
    return row

def audit(c,actor,userid,action,details=None):c.execute('INSERT INTO admin_audit VALUES(?,?,?,?,?,?)',(uid(),actor,userid,action,json.dumps(details or {},ensure_ascii=False),now()))

@router.get('/api/admin/users')
def users(q:str='',limit:int=50,offset:int=0,u=Depends(developer)):
    if not 1<=limit<=100 or offset<0:raise HTTPException(400,'分页参数无效')
    with db() as c:
        c.execute('BEGIN IMMEDIATE');params=('%'+q.strip()+'%',)*2 + (q.strip(),)
        where="email NOT LIKE '%@wallet.evidenceflow.invalid' AND (email LIKE ? OR name LIKE ? OR number=?)"
        count=c.execute('SELECT COUNT(*) FROM users JOIN user_numbers ON user_id=users.id WHERE '+where,params).fetchone()[0];result=[]
        for row in c.execute('SELECT id,CAST(number AS TEXT) uid,email,name,created,developer,disabled FROM users JOIN user_numbers ON user_id=users.id WHERE '+where+' ORDER BY created DESC,id LIMIT ? OFFSET ?',(*params,limit,offset)).fetchall():
            r=dict(row);r['balance']=balance(c,r['id']);r['points']=r['balance']['tokens']/TOKENS_PER_POINT;r['meetings']=c.execute('SELECT COUNT(*) FROM meetings m JOIN workspaces w ON w.id=m.workspace_id WHERE w.user_id=?',(r['id'],)).fetchone()[0];result.append(r)
        plans=[{'id':key,'name':p['name'],'months':p['months']} for key,p in PLANS.items() if p['kind']=='subscription']
        return {'users':result,'total':count,'subscription_plans':plans}

@router.post('/api/admin/users/{userid}/credits')
def grant(userid:str,d:Grant,u=Depends(developer)):
    tokens=int(d.points*TOKENS_PER_POINT);minutes=float(d.minutes)
    if not tokens and not minutes:raise HTTPException(400,'请输入要发放的额度')
    with db() as c:
        c.execute('BEGIN IMMEDIATE');target(c,userid)
        if c.execute('SELECT 1 FROM admin_benefits WHERE request_key=?',(d.request_key,)).fetchone():
            raise HTTPException(409,'操作编号已被其他请求使用')
        old=c.execute('SELECT * FROM admin_grants WHERE request_key=?',(d.request_key,)).fetchone()
        if old:
            if (old['actor_id'],old['target_id'],old['minutes'],old['tokens'],old['reason'])!=(u['id'],userid,minutes,tokens,d.reason):raise HTTPException(409,'操作编号已被其他请求使用')
            return {'ok':True,'id':old['entitlement_id'],'duplicate':True}
        if is_unlimited(c,userid):raise HTTPException(400,'开发者已拥有无限额度')
        eid=uid();c.execute('INSERT INTO entitlements(id,user_id,plan,minutes,requests,expires,created,kind,permanent,tokens) VALUES(?,?,?,?,?,?,?,?,?,?)',(eid,userid,'开发者发放',minutes,0,PERPETUAL_EXPIRY,now(),'package',1,tokens))
        c.execute('INSERT INTO admin_grants VALUES(?,?,?,?,?,?,?,?)',(d.request_key,u['id'],userid,eid,minutes,tokens,d.reason,now()));audit(c,u['id'],userid,'grant',{'minutes':minutes,'points':str(d.points),'reason':d.reason})
    return {'ok':True,'id':eid,'duplicate':False}

@router.patch('/api/admin/users/{userid}')
def edit(userid:str,d:UserEdit,u=Depends(developer)):
    with db() as c:
        c.execute('BEGIN IMMEDIATE');r=target(c,userid)
        if r['developer'] and d.disabled:raise HTTPException(400,'不能停用开发者账号')
        if d.name is not None:
            if not d.name.strip():raise HTTPException(400,'请输入名称')
            c.execute('UPDATE users SET name=? WHERE id=?',(d.name.strip(),userid))
        if d.disabled is not None:
            c.execute('UPDATE users SET disabled=? WHERE id=?',(int(d.disabled),userid))
            if d.disabled:c.execute('DELETE FROM sessions WHERE user_id=?',(userid,))
        audit(c,u['id'],userid,'edit',d.model_dump(exclude_none=True))
    return {'ok':True}

@router.post('/api/admin/users/{userid}/revoke-sessions')
def revoke_sessions(userid:str,u=Depends(developer)):
    with db() as c:
        c.execute('BEGIN IMMEDIATE');target(c,userid);c.execute('DELETE FROM sessions WHERE user_id=?',(userid,));audit(c,u['id'],userid,'revoke_sessions')
    return {'ok':True}

@router.post('/api/admin/users/{userid}/password')
def reset_password(userid:str,d:ResetPassword,u=Depends(developer)):
    with db() as c:
        c.execute('BEGIN IMMEDIATE');target(c,userid);c.execute('UPDATE users SET password=? WHERE id=?',(hashed(d.password),userid));c.execute('DELETE FROM sessions WHERE user_id=?',(userid,));audit(c,u['id'],userid,'reset_password')
    return {'ok':True}

@router.get('/api/admin/audit')
def audit_log(u=Depends(developer)):
    with db() as c:return [dict(r) for r in c.execute('SELECT a.*,u.email target_email FROM admin_audit a JOIN users u ON u.id=a.target_id ORDER BY a.created DESC LIMIT 100')]


@router.get('/api/admin/provider-balances')
async def get_provider_balances(response: Response, u=Depends(developer)):
    response.headers['Cache-Control'] = 'private, no-store'
    return await provider_balances()
