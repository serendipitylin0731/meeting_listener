"""Calendar-month subscription periods, renewal quotes, and paid upgrades."""
import json,math
from fractions import Fraction
from datetime import datetime,timezone,timedelta
from fastapi import HTTPException
from .catalog import PLANS,token_quota,PERPETUAL_EXPIRY
from .core import uid,now,add_months
RANK={'lite':1,'standard':2,'pro':3,'business':1,'business_plus':2}

def migrate_periods(c,userid=None):
    from .catalog import order_plan
    for order in c.execute("SELECT * FROM orders o WHERE status='paid' AND (billing_kind='subscription' OR plan IN ('month','team','year')) AND (? IS NULL OR user_id=?) AND NOT EXISTS(SELECT 1 FROM subscription_periods p WHERE p.order_id=o.id)",(userid,userid)).fetchall():
        if c.execute('SELECT 1 FROM subscription_periods WHERE order_id=?',(order['id'],)).fetchone():continue
        p=order_plan(order)
        if not p or not p.get('months') or p.get('_fulfillment',{}).get('mode') in ('upgrade','restart'):continue
        start=order['subscription_start'] or order['paid_at']
        if not start:continue
        create_periods(c,dict(order),p,datetime.fromisoformat(start),True)
        c.execute("UPDATE orders SET billing_kind='subscription',subscription_start=COALESCE(subscription_start,?),subscription_end=COALESCE(subscription_end,?) WHERE id=?",(start,add_months(datetime.fromisoformat(start),p['months']).isoformat(),order['id']))
        c.execute("UPDATE entitlements SET kind='subscription' WHERE id IN(SELECT entitlement_id FROM billing_cycles WHERE order_id=?)",(order['id'],))

def create_periods(c,order,plan,start,migrating=False):
    for i in range(plan['months']):
        ent=c.execute('SELECT entitlement_id FROM billing_cycles WHERE order_id=? AND cycle=?',(order['id'],i)).fetchone()
        if not ent and i==0:
            old=c.execute('SELECT id FROM entitlements WHERE order_id=?',(order['id'],)).fetchone()
            if old:
                ent=old;c.execute('INSERT OR IGNORE INTO billing_cycles VALUES(?,?,?)',(order['id'],i,old[0]))
        c.execute('INSERT INTO subscription_periods(id,order_id,cycle,user_id,plan_snapshot,starts,ends,price_cents,minutes,tokens,entitlement_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(uid(),order['id'],i,order['user_id'],json.dumps(plan,ensure_ascii=False),add_months(start,i).isoformat(),add_months(start,i+1).isoformat(),plan['price']/plan['months'],plan['minutes'],token_quota(plan),ent[0] if ent else None))
    if not migrating:c.execute('UPDATE orders SET subscription_start=?,subscription_end=? WHERE id=?',(start.isoformat(),add_months(start,plan['months']).isoformat(),order['id']))

def refresh(c,userid):
    migrate_periods(c,userid)
    stamp=now()
    for period in c.execute('SELECT * FROM subscription_periods WHERE user_id=? AND retired=0 AND starts<=? AND ends>?',(userid,stamp,stamp)).fetchall():
        if period['entitlement_id']:continue
        plan=json.loads(period['plan_snapshot']);eid=uid()
        c.execute('INSERT INTO entitlements(id,user_id,order_id,plan,minutes,requests,expires,created,kind,permanent,tokens) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(eid,userid,period['order_id'] if period['cycle']==0 else None,c.execute('SELECT plan FROM orders WHERE id=?',(period['order_id'],)).fetchone()[0],period['minutes'],plan.get('requests',0),period['ends'],period['starts'],'subscription',0,period['tokens']))
        c.execute('INSERT OR IGNORE INTO billing_cycles VALUES(?,?,?)',(period['order_id'],period['cycle'],eid));c.execute('UPDATE subscription_periods SET entitlement_id=? WHERE id=?',(eid,period['id']))

def active_period(c,userid):
    refresh(c,userid)
    return c.execute('SELECT * FROM subscription_periods WHERE user_id=? AND retired=0 AND starts<=? AND ends>? ORDER BY starts DESC LIMIT 1',(userid,now(),now())).fetchone()

def seat_limit(c,userid):
    p=c.execute('SELECT plan_snapshot FROM subscription_periods WHERE user_id=? AND retired=0 AND starts<=? AND ends>? ORDER BY starts DESC LIMIT 1',(userid,now(),now())).fetchone()
    return json.loads(p['plan_snapshot']).get('seats',5) if p else 5

def period_view(c,userid):
    refresh(c,userid);result=[]
    for r in c.execute('SELECT * FROM subscription_periods WHERE user_id=? AND retired=0 AND ends>? ORDER BY starts',(userid,now())):
        p=json.loads(r['plan_snapshot']);result.append({'id':r['id'],'name':p['name'],'tier':p.get('tier'),'starts':r['starts'],'ends':r['ends'],'active':r['starts']<=now(),'minutes':r['minutes'],'points':r['tokens']/1000,'seats':p.get('seats',1)})
    return result

def quote(c,userid,actor,planid,mode='auto'):
    if planid not in PLANS:raise HTTPException(400,'套餐不存在')
    plan=dict(PLANS[planid]);is_enterprise=bool(c.execute('SELECT 1 FROM organizations WHERE wallet_user_id=?',(userid,)).fetchone())
    if plan['kind']=='subscription' and (plan.get('audience')=='enterprise')!=is_enterprise:raise HTTPException(400,'请选择对应账户的订阅')
    if plan['kind']=='package' and plan.get('audience')=='enterprise' and not is_enterprise:raise HTTPException(400,'请在企业账户中购买企业大额包')
    if plan['kind']=='subscription' and c.execute("SELECT 1 FROM orders WHERE user_id=? AND status='pending' AND payment_expires>? AND billing_kind='subscription'",(userid,now())).fetchone():raise HTTPException(409,'已有待支付的订阅订单，请先完成或等待过期')
    current=active_period(c,userid);future=c.execute('SELECT * FROM subscription_periods WHERE user_id=? AND retired=0 AND ends>? ORDER BY starts',(userid,now())).fetchall()
    current_plan=json.loads(current['plan_snapshot']) if current else None
    rank=RANK.get(plan.get('tier'),0);current_rank=RANK.get((current_plan or {}).get('tier'),0)
    max_rank=max([RANK.get(json.loads(p['plan_snapshot']).get('tier'),0) for p in future],default=0)
    if plan['kind']=='subscription' and (rank<max_rank or (future and not current_rank and current)):
        raise HTTPException(409,'当前订阅有效期间不能购买更低档位；历史订阅请到期后更换')
    if mode=='auto':mode='renew' if future and rank==current_rank else 'upgrade' if current and rank>current_rank else 'purchase'
    if plan['kind']=='package':mode='purchase'
    if plan['kind']=='subscription' and current and rank>current_rank and mode in ('purchase','renew'):raise HTTPException(400,'请明确选择本期升级或重开周期')
    if plan['kind']=='subscription' and current and rank==current_rank and mode=='purchase':mode='renew'
    stamp=now();details={'mode':mode};amount=plan['price']
    if mode in ('upgrade','restart'):
        if not current or rank<=current_rank:raise HTTPException(409,'请选择比当前订阅更高的档位')
        details.update(period_id=current['id'],revision=current['revision'],ends=current['ends'],quoted_at=stamp)
        if mode=='upgrade':
            target=PLANS['sub_'+plan['tier']+'_1'];plan=dict(target)
            end=datetime.fromisoformat(current['ends']);start=datetime.fromisoformat(current['starts']);at=datetime.fromisoformat(stamp)
            ratio=Fraction((end-at)//timedelta(microseconds=1),(end-start)//timedelta(microseconds=1))
            old_price=Fraction(current_plan['price'],current_plan['months'])
            amount=math.ceil((target['price']-old_price)*ratio)
            if amount<100:raise HTTPException(409,'本期即将结束，请选择重开周期或到期后订阅')
            details.update(ratio=float(ratio),add_minutes=math.floor(max(0,target['minutes']-current_plan['minutes'])*ratio*2)/2,add_tokens=math.floor(max(0,target['tokens']-token_quota(current_plan))*ratio))
        else:
            # The full new price preserves the old unused quota; it is not also credited as money.
            ent=c.execute('SELECT * FROM entitlements WHERE id=?',(current['entitlement_id'],)).fetchone()
            details.update(carry_minutes=ent['minutes'],carry_tokens=ent['tokens'],future_months=max(0,len(future)-1))
    elif mode not in ('purchase','renew'):raise HTTPException(400,'不支持的购买方式')
    elif plan['kind']=='subscription':
        start=max([p['ends'] for p in future]+[stamp]);details['starts']=start
        details['ends']=add_months(datetime.fromisoformat(start),plan['months']).isoformat()
    if plan['kind']=='subscription':plan['_fulfillment']=details
    qid=uid();expires=(datetime.fromisoformat(now())+timedelta(minutes=15)).isoformat()
    if mode in ('upgrade','restart'):expires=min(expires,current['ends'])
    c.execute('INSERT INTO checkout_quotes(id,actor_id,user_id,plan,mode,amount,snapshot,expires) VALUES(?,?,?,?,?,?,?,?)',(qid,actor,userid,planid,mode,amount,json.dumps(plan,ensure_ascii=False),expires))
    return {'id':qid,'plan':planid,'mode':mode,'amount':amount,'details':details,'expires':expires,'minutes':plan['minutes'],'points':token_quota(plan)/1000,'name':plan['name'],'months':plan.get('months')}

def bank(c,order,plan,minutes,tokens,label):
    c.execute('INSERT INTO entitlements(id,user_id,order_id,plan,minutes,requests,expires,created,kind,permanent,tokens) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(uid(),order['user_id'],order['id'],label,minutes,0,PERPETUAL_EXPIRY,now(),'package',1,tokens))

def fulfill(c,order,plan):
    d=plan.get('_fulfillment',{});mode=d.get('mode','purchase');stamp=now();userid=order['user_id']
    if mode in ('upgrade','restart'):
        source=c.execute('SELECT * FROM subscription_periods WHERE id=? AND user_id=?',(d['period_id'],userid)).fetchone()
        valid=source and not source['retired'] and source['revision']==d['revision'] and source['starts']<=stamp and (mode=='restart' or stamp<source['ends'])
        if not valid:
            # A delayed payment never revokes a newer plan or disappears after being received.
            if mode=='restart':
                last=c.execute('SELECT MAX(ends) FROM subscription_periods WHERE user_id=? AND retired=0',(userid,)).fetchone()[0]
                create_periods(c,order,plan,datetime.fromisoformat(max(stamp,last or stamp)));refresh(c,userid)
                c.execute('UPDATE orders SET fulfillment_note=? WHERE id=?',('原周期已被其他订阅变更，本次完整订阅已顺延，未重复结转或覆盖新的订阅。',order['id']));return
            months=plan.get('months',1)
            bank(c,order,plan,d.get('add_minutes',plan['minutes']*months),d.get('add_tokens',token_quota(plan)*months),'升级订单补发额度')
            c.execute("UPDATE orders SET billing_kind='package',fulfillment_note=? WHERE id=?",('原升级期已结束或变更，本单约定额度已转入永久额度包，未降低当前订阅。',order['id']));return
        if mode=='upgrade':
            c.execute('UPDATE entitlements SET minutes=minutes+?,tokens=tokens+? WHERE id=?',(d['add_minutes'],d['add_tokens'],source['entitlement_id']))
            c.execute('UPDATE subscription_periods SET minutes=minutes+?,tokens=tokens+?,price_cents=?,plan_snapshot=?,revision=revision+1 WHERE id=?',(d['add_minutes'],d['add_tokens'],plan['price'],json.dumps(plan,ensure_ascii=False),source['id']))
            c.execute("UPDATE orders SET billing_kind='upgrade',subscription_start=?,subscription_end=? WHERE id=?",(stamp,source['ends'],order['id']));return
        c.execute("UPDATE entitlements SET kind='package',plan='升级结转额度',permanent=1,expires=? WHERE id=?",(PERPETUAL_EXPIRY,source['entitlement_id']))
        c.execute('UPDATE subscription_periods SET retired=1,ends=?,revision=revision+1 WHERE id=?',(stamp,source['id']))
        later=c.execute('SELECT * FROM subscription_periods WHERE user_id=? AND retired=0 AND starts>=? ORDER BY starts',(userid,source['ends'])).fetchall()
        end=add_months(datetime.fromisoformat(stamp),plan['months'])
        for i,p in enumerate(later):
            begin=add_months(end,i).isoformat();finish=add_months(end,i+1).isoformat()
            c.execute('UPDATE subscription_periods SET starts=?,ends=?,revision=revision+1 WHERE id=?',(begin,finish,p['id']))
            if p['entitlement_id']:c.execute('UPDATE entitlements SET created=?,expires=? WHERE id=?',(begin,finish,p['entitlement_id']))
        for oid in {p['order_id'] for p in later}|{source['order_id']}:
            last=c.execute('SELECT MAX(ends) FROM subscription_periods WHERE order_id=?',(oid,)).fetchone()[0];c.execute('UPDATE orders SET subscription_end=? WHERE id=?',(last,oid))
        create_periods(c,order,plan,datetime.fromisoformat(stamp));refresh(c,userid);return
    if plan.get('months'):
        last=c.execute('SELECT MAX(ends) FROM subscription_periods WHERE user_id=? AND retired=0',(userid,)).fetchone()[0]
        create_periods(c,order,plan,datetime.fromisoformat(max(stamp,last or stamp)));refresh(c,userid)
    else:
        permanent=bool(plan.get('permanent'));until=PERPETUAL_EXPIRY if permanent else (datetime.fromisoformat(now())+timedelta(days=plan.get('days',365))).isoformat()
        c.execute('INSERT INTO entitlements(id,user_id,order_id,plan,minutes,requests,expires,created,kind,permanent,tokens) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(uid(),userid,order['id'],order['plan'],plan['minutes'],plan.get('requests',0),until,stamp,'package',int(permanent),token_quota(plan)))
