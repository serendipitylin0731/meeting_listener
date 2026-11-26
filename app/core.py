import base64, hashlib, hmac, os, secrets, uuid, json
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException, Request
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

def user(request: Request):
    token=request.cookies.get('ef_session','')
    digest=hashlib.sha256(token.encode()).hexdigest()
    with db() as c:
        row=c.execute('SELECT users.id,users.email,users.name FROM sessions JOIN users ON users.id=sessions.user_id WHERE sessions.id=? AND expires>?',(digest,now())).fetchone()
    if not row: raise HTTPException(401,'请先登录')
    return dict(row)

def session(c, user_id):
    token=secrets.token_urlsafe(32)
    c.execute('INSERT INTO sessions VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),user_id,expiry(30)))
    return token

def own_workspace(c,wid,userid):
    row=c.execute('SELECT * FROM workspaces WHERE id=? AND user_id=?',(wid,userid)).fetchone()
    if not row: raise HTTPException(404,'工作区不存在')
    return row

def own_meeting(c,mid,userid):
    row=c.execute('SELECT m.* FROM meetings m JOIN workspaces w ON w.id=m.workspace_id WHERE m.id=? AND w.user_id=?',(mid,userid)).fetchone()
    if not row: raise HTTPException(404,'会议不存在')
    return row

def own_thread(c,tid,userid):
    row=c.execute('SELECT t.* FROM threads t JOIN workspaces w ON w.id=t.workspace_id WHERE t.id=? AND w.user_id=?',(tid,userid)).fetchone()
    if not row: raise HTTPException(404,'对话不存在')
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
    from .catalog import order_plan
    current=datetime.now(timezone.utc)
    orders=c.execute("SELECT * FROM orders WHERE user_id=? AND status='paid' AND (billing_kind='subscription' OR plan IN ('month','team','year'))",(userid,)).fetchall()
    for order in orders:
        plan=order_plan(order)
        if not plan or not plan.get('months'): continue
        start=datetime.fromisoformat(order['subscription_start'] or order['paid_at'])
        end=add_months(start,plan['months'])
        if not order['subscription_start'] or not order['subscription_end']:
            c.execute("UPDATE orders SET billing_kind='subscription',subscription_start=?,subscription_end=? WHERE id=?",(start.isoformat(),end.isoformat(),order['id']))
        c.execute("UPDATE entitlements SET kind='subscription' WHERE id IN (SELECT entitlement_id FROM billing_cycles WHERE order_id=?)",(order['id'],))
        if current<start or current>=end: continue
        cycle=(current.year-start.year)*12+current.month-start.month
        if current<add_months(start,cycle): cycle-=1
        grant_subscription_cycle(c,order,plan,start,cycle)

def balance_breakdown(c,userid):
    refresh_cycles(c,userid)
    result={'subscription':{'minutes':0,'tokens':0},'package':{'minutes':0,'tokens':0}}
    for row in c.execute('SELECT kind,COALESCE(SUM(minutes),0) m,COALESCE(SUM(tokens),0) r FROM entitlements WHERE user_id=? AND expires>? GROUP BY kind',(userid,now())):
        result[row['kind']]={'minutes':row['m'],'tokens':row['r']}
    return result

def balance(c,userid):
    refresh_cycles(c,userid)
    row=c.execute('SELECT COALESCE(SUM(minutes),0) m,COALESCE(SUM(tokens),0) r FROM entitlements WHERE user_id=? AND expires>?',(userid,now())).fetchone()
    return {'minutes':row['m'],'tokens':row['r']}

def quota_overview(c,userid):
    buckets=balance_breakdown(c,userid)
    total={kind:sum(b[kind] for b in buckets.values()) for kind in ('minutes','tokens')}
    spent={bucket:{'minutes':0,'tokens':0} for bucket in buckets}
    for r in c.execute("SELECT e.kind bucket,u.kind resource,SUM(a.amount) amount FROM usage_allocations a JOIN usage u ON u.id=a.usage_id JOIN entitlements e ON e.id=a.entitlement_id WHERE e.user_id=? AND e.expires>? AND u.kind IN ('minutes','tokens') GROUP BY e.kind,u.kind",(userid,now())):
        spent[r['bucket']][r['resource']]=r['amount']
    def percent(left,used):return min(100,round(left/(left+used)*100,1)) if left+used else 0
    return {'balance':total,'balance_breakdown':buckets,
            'remaining_percent':{kind:percent(total[kind],sum(s[kind] for s in spent.values())) for kind in total},
            'ai_remaining_percent':{bucket:percent(buckets[bucket]['tokens'],spent[bucket]['tokens']) for bucket in buckets}}

def charge(c,userid,kind,amount,description):
    if kind not in ('minutes','requests','tokens') or amount<1: raise ValueError('invalid charge')
    refresh_cycles(c,userid)
    rows=c.execute(f"SELECT id,{kind} AS available FROM entitlements WHERE user_id=? AND expires>? AND {kind}>0 ORDER BY CASE WHEN kind='subscription' THEN 0 ELSE 1 END,expires,created,id",(userid,now())).fetchall()
    if sum(r['available'] for r in rows)<amount: raise HTTPException(402,'可用额度不足，请先购买套餐')
    use=uid(); c.execute('INSERT INTO usage VALUES(?,?,?,?,?,?)',(use,userid,kind,amount,description,now()))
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
    row=c.execute('SELECT kind,amount FROM usage WHERE id=?',(usage_id,)).fetchone()
    if not row or amount>row['amount']:raise RuntimeError('无效的额度返还')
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
