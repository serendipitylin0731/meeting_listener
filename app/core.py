import base64, hashlib, hmac, os, secrets, uuid, json
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException, Request, Depends
from .db import db
from .catalog import token_quota

def uid(): return uuid.uuid4().hex
def now(): return datetime.now(timezone.utc).isoformat()
def expiry(days): return (datetime.now(timezone.utc)+timedelta(days=days)).isoformat()
def hashed(password):
    salt=secrets.token_bytes(16)
    key=hashlib.pbkdf2_hmac('sha256', password.encode(),salt,310000)
    return base64.b64encode(salt+key).decode()
def verify(password, stored):
    try:
        raw=base64.b64decode(stored)
        return hmac.compare_digest(raw[16:],hashlib.pbkdf2_hmac('sha256',password.encode(),raw[:16],310000))
    except Exception: return False

def public_uid(c, userid):
    return str(c.execute('SELECT number FROM user_numbers WHERE user_id=?', (userid,)).fetchone()[0])


def resolve_uid(c, value):
    # Existing bookmarked conversations and older clients may still use the internal ID.
    if len(value) == 8 and value.isascii() and value.isdigit():
        row = c.execute('SELECT user_id FROM user_numbers WHERE number=?', (int(value),)).fetchone()
        if not row:
            raise HTTPException(404, '未找到该 UID')
        return row[0]
    return value


def user(request: Request):
    token=request.cookies.get('ef_session','')
    digest=hashlib.sha256(token.encode()).hexdigest()
    with db() as c:
        row=c.execute('SELECT users.id,users.email,users.name,users.developer,CAST(n.number AS TEXT) uid FROM sessions JOIN users ON users.id=sessions.user_id JOIN user_numbers n ON n.user_id=users.id WHERE sessions.id=? AND expires>? AND users.disabled=0',(digest,now())).fetchone()
    if not row: raise HTTPException(401,'请先登录')
    return dict(row)

def is_unlimited(c,userid):
    r=c.execute('SELECT developer,disabled FROM users WHERE id=?',(userid,)).fetchone()
    return bool(r and r['developer'] and not r['disabled'])

def developer(u=Depends(user)):
    if not u.get('developer'):raise HTTPException(403,'仅开发者可操作')
    return u

def meeting_wallet(c,mid,userid):
    m=own_meeting(c,mid,userid)
    return c.execute('SELECT user_id FROM workspaces WHERE id=?',(m['workspace_id'],)).fetchone()[0]

def session(c, user_id):
    token=secrets.token_urlsafe(32)
    c.execute('INSERT INTO sessions VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),user_id,expiry(30)))
    return token

def own_workspace(c,wid,userid):
    row=c.execute('SELECT * FROM workspaces WHERE id=? AND user_id=?',(wid,userid)).fetchone()
    if not row:raise HTTPException(404,'会议不存在')
    return row

def own_meeting(c,mid,userid):
    row=c.execute('SELECT m.* FROM meetings m WHERE m.id=?',(mid,)).fetchone()
    if not row:raise HTTPException(404,'会议不存在')
    own_workspace(c,row['workspace_id'],userid)
    return row

def own_thread(c,tid,userid):
    row=c.execute('SELECT * FROM threads WHERE id=?',(tid,)).fetchone()
    if not row:raise HTTPException(404,'对话不存在')
    own_workspace(c,row['workspace_id'],userid)
    if row['creator_id'] and row['creator_id']!=userid:raise HTTPException(404,'对话不存在')
    return row

def add_months(date,months):
    import calendar
    n=date.year*12+date.month-1+months
    year,month=divmod(n,12); month+=1
    return date.replace(year=year,month=month,day=min(date.day,calendar.monthrange(year,month)[1]))

def grant_subscription_cycle(c,order,plan,start,cycle):
    if c.execute('SELECT 1 FROM billing_cycles WHERE order_id=? AND cycle=?',(order['id'],cycle)).fetchone(): return
    begin=add_months(start,cycle); end=add_months(start,cycle+1); ent=uid()
    c.execute('INSERT INTO entitlements(id,user_id,order_id,plan,minutes,requests,expires,created,kind,permanent,tokens) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(ent,order['user_id'],order['id'] if cycle==0 else None,order['plan'],plan['minutes'],plan.get('requests',0),end.isoformat(),begin.isoformat(),'subscription',0,token_quota(plan)))
    c.execute('INSERT INTO billing_cycles VALUES(?,?,?)',(order['id'],cycle,ent))

def refresh_cycles(c,userid):
    from .subscriptions import refresh
    refresh(c,userid)

def balance_breakdown(c,userid):
    refresh_cycles(c,userid)
    result={'subscription':{'minutes':0,'tokens':0},'package':{'minutes':0,'tokens':0}}
    for row in c.execute('SELECT kind,COALESCE(SUM(minutes),0) m,COALESCE(SUM(tokens),0) r FROM entitlements WHERE user_id=? AND expires>? AND created<=? GROUP BY kind',(userid,now(),now())):
        result[row['kind']]={'minutes':row['m'],'tokens':row['r']}
    return result

def balance(c,userid):
    refresh_cycles(c,userid)
    row=c.execute('SELECT COALESCE(SUM(minutes),0) m,COALESCE(SUM(tokens),0) r FROM entitlements WHERE user_id=? AND expires>? AND created<=?',(userid,now(),now())).fetchone()
    return {'minutes':row['m'],'tokens':row['r']}

def quota_overview(c,userid):
    buckets=balance_breakdown(c,userid)
    total={kind:sum(b[kind] for b in buckets.values()) for kind in ('minutes','tokens')}
    spent={bucket:{'minutes':0,'tokens':0} for bucket in buckets}
    for r in c.execute("SELECT e.kind bucket,u.kind resource,SUM(a.amount) amount FROM usage_allocations a JOIN usage u ON u.id=a.usage_id JOIN entitlements e ON e.id=a.entitlement_id WHERE e.user_id=? AND e.expires>? AND e.created<=? AND u.kind IN ('minutes','tokens') GROUP BY e.kind,u.kind",(userid,now(),now())):
        spent[r['bucket']][r['resource']]=r['amount']
    def percent(left,used):return min(100,round(left/(left+used)*100,1)) if left+used else 0
    subscription=bool(c.execute("SELECT 1 FROM entitlements WHERE user_id=? AND kind='subscription' AND expires>? AND created<=? LIMIT 1",(userid,now(),now())).fetchone())
    display_bucket='subscription' if subscription else 'package'
    return {'unlimited':is_unlimited(c,userid),'balance':total,'balance_breakdown':buckets,'has_subscription':subscription,'display_bucket':display_bucket,
            'display':{'minutes':buckets[display_bucket]['minutes'],'points':buckets[display_bucket]['tokens']/1000},
            'points':{k:b['tokens']/1000 for k,b in buckets.items()},
            'bucket_percent':{bucket:{kind:percent(buckets[bucket][kind],spent[bucket][kind]) for kind in ('minutes','tokens')} for bucket in buckets},
            'remaining_percent':{kind:percent(total[kind],sum(s[kind] for s in spent.values())) for kind in total},
            'ai_remaining_percent':{bucket:percent(buckets[bucket]['tokens'],spent[bucket]['tokens']) for bucket in buckets}}

def charge(c,userid,kind,amount,description,actor_id=None):
    if kind not in ('minutes','requests','tokens') or amount<1: raise ValueError('invalid charge')
    if is_unlimited(c,userid):
        use=uid();c.execute('INSERT INTO usage(id,user_id,kind,amount,description,created,actor_id,unlimited) VALUES(?,?,?,?,?,?,?,1)',(use,userid,kind,amount,description,now(),actor_id or userid));return use
    refresh_cycles(c,userid)
    rows=c.execute(f"SELECT id,{kind} AS available FROM entitlements WHERE user_id=? AND expires>? AND created<=? AND {kind}>0 ORDER BY CASE WHEN kind='subscription' THEN 0 ELSE 1 END,expires,created,id",(userid,now(),now())).fetchall()
    if sum(r['available'] for r in rows)<amount: raise HTTPException(402,'可用额度不足，请先购买套餐')
    use=uid(); c.execute('INSERT INTO usage(id,user_id,kind,amount,description,created,actor_id) VALUES(?,?,?,?,?,?,?)',(use,userid,kind,amount,description,now(),actor_id or userid))
    left=amount
    for row in rows:
        take=min(left,row['available'])
        c.execute(f'UPDATE entitlements SET {kind}={kind}-? WHERE id=?',(take,row['id']))
        c.execute('INSERT INTO usage_allocations VALUES(?,?,?)',(use,row['id'],take))
        left-=take
        if left==0: break
    return use

def restore_usage(c,usage_id,amount):
    if amount<=0:return
    row=c.execute('SELECT kind,amount,unlimited FROM usage WHERE id=?',(usage_id,)).fetchone()
    if not row or amount>row['amount']:raise RuntimeError('无效的额度返还')
    if row['unlimited']:
        c.execute('UPDATE usage SET amount=amount-? WHERE id=?',(amount,usage_id));return
    left=amount
    for a in c.execute('SELECT * FROM usage_allocations WHERE usage_id=? ORDER BY rowid DESC',(usage_id,)).fetchall():
        restored=min(left,a['amount']);c.execute(f'UPDATE entitlements SET {row["kind"]}={row["kind"]}+? WHERE id=?',(restored,a['entitlement_id']))
        if restored==a['amount']:c.execute('DELETE FROM usage_allocations WHERE usage_id=? AND entitlement_id=?',(usage_id,a['entitlement_id']))
        else:c.execute('UPDATE usage_allocations SET amount=amount-? WHERE usage_id=? AND entitlement_id=?',(restored,usage_id,a['entitlement_id']))
        left-=restored
        if not left:break
    if left:raise RuntimeError('额度分配记录不完整')
    c.execute('UPDATE usage SET amount=amount-? WHERE id=?',(amount,usage_id))

def refund(c,usage_id):
    row=c.execute('SELECT amount FROM usage WHERE id=?',(usage_id,)).fetchone()
    if not row:return
    amount=row['amount']/2
    inserted=c.execute('INSERT OR IGNORE INTO usage_refunds VALUES(?,?,?)',(usage_id,amount,now()))
    if inserted.rowcount==1:restore_usage(c,usage_id,amount)
