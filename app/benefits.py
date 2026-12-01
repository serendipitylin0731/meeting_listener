"""Account-bound refill cards and administrator-funded subscription periods."""
import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .admin import audit, target
from .catalog import PLANS, TOKENS_PER_POINT
from .core import developer, now, uid, user
from .db import db
from .subscriptions import active_period, fulfill, refresh

router = APIRouter()


class Benefit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_key: UUID
    reason: str = Field(default='管理员发放', min_length=1, max_length=200)


class SubscriptionGrant(Benefit):
    kind: Literal['subscription']
    plan: str


class CardGrant(Benefit):
    kind: Literal['refill']
    quantity: int = Field(default=1, ge=1, le=100)


class Redemption(BaseModel):
    period_id: str
    revision: int = Field(ge=0)


def grant_subscription(c, userid, plan_id, stamp):
    plan = PLANS.get(plan_id)
    if not plan or plan['kind'] != 'subscription':
        raise HTTPException(400, '请选择有效的订阅档位和周期')
    if c.execute("""SELECT 1 FROM orders WHERE user_id=? AND billing_kind='subscription'
                    AND status='pending' AND payment_expires>?""", (userid,stamp)).fetchone():
        raise HTTPException(409, '用户有待支付的订阅订单，请在订单结束后发放')
    refresh(c, userid)
    # Gifted periods use the same calendar and allowances, with zero paid consideration.
    plan = {**plan, 'price': 0}
    oid = uid()
    c.execute("""INSERT INTO orders(id,user_id,plan,amount,status,created,plan_snapshot,billing_kind)
                 VALUES(?,?,?,0,'granted',?,?,'subscription')""",
              (oid,userid,plan_id,stamp,json.dumps(plan,ensure_ascii=False)))
    fulfill(c, {'id':oid,'user_id':userid,'plan':plan_id}, plan)
    period = c.execute('SELECT subscription_start,subscription_end FROM orders WHERE id=?',(oid,)).fetchone()
    return {'order_id':oid, 'starts':period[0], 'ends':period[1]}


@router.post('/api/admin/users/{userid}/benefits')
def grant_benefit(userid: str, d: Annotated[SubscriptionGrant | CardGrant, Field(discriminator='kind')], admin=Depends(developer)):
    key = str(d.request_key)
    details = d.model_dump(exclude={'request_key'})
    payload = json.dumps(details, ensure_ascii=False, sort_keys=True)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute('SELECT 1 FROM admin_grants WHERE request_key=?',(key,)).fetchone():
            raise HTTPException(409,'发放编号已被其他操作使用')
        prior = c.execute('SELECT * FROM admin_benefits WHERE request_key=?', (key,)).fetchone()
        if prior:
            if (prior['actor_id'],prior['user_id'],prior['payload']) != (admin['id'],userid,payload):
                raise HTTPException(409, '发放编号已被其他操作使用')
            return json.loads(prior['result'])
        recipient = target(c,userid)
        if recipient['developer']:
            raise HTTPException(400,'开发者已拥有无限额度')
        stamp = now()
        c.execute('INSERT INTO admin_benefits VALUES(?,?,?,?,?)',(key,admin['id'],userid,payload,'{}'))
        if d.kind == 'subscription':
            result = grant_subscription(c,userid,d.plan,stamp)
        else:
            c.executemany('INSERT INTO refill_cards(id,user_id,issue_key,created) VALUES(?,?,?,?)',
                          [(uid(),userid,key,stamp) for _ in range(d.quantity)])
            result = {'quantity':d.quantity}
        c.execute('UPDATE admin_benefits SET result=? WHERE request_key=?',(json.dumps(result),key))
        audit(c,admin['id'],userid,'grant_'+d.kind,{**details,**result})
        return result


def refill_inventory(c, userid):
    count, card = c.execute('SELECT COUNT(*),MIN(id) FROM refill_cards WHERE user_id=? AND used IS NULL',(userid,)).fetchone()
    status = {'count':count,'next_id':card,'period_id':None,'can_use':False}
    period = active_period(c,userid)
    if period:
        balance = c.execute('SELECT minutes,tokens FROM entitlements WHERE id=?',(period['entitlement_id'],)).fetchone()
        status.update(period_id=period['id'],revision=period['revision'],ends=period['ends'],
                      minutes=period['minutes'],points=period['tokens']/TOKENS_PER_POINT,
                      can_use=bool(count and (balance['minutes'] < period['minutes'] or balance['tokens'] < period['tokens'])))
    return status


@router.post('/api/me/refill-cards/{card_id}/redeem')
def redeem(card_id: str, d: Redemption, account=Depends(user)):
    userid = account['id']
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        card = c.execute('SELECT * FROM refill_cards WHERE id=? AND user_id=?',(card_id,userid)).fetchone()
        if not card:
            raise HTTPException(404, '充值卡不存在')
        if card['used']:
            return {'used':card['used'], 'added_minutes':card['added_minutes'], 'added_tokens':card['added_tokens']}
        period = active_period(c,userid)
        if not period:
            raise HTTPException(409,'需要有效订阅才能使用充值卡')
        if (period['id'],period['revision']) != (d.period_id,d.revision):
            raise HTTPException(409,'订阅周期已变化，请刷新后确认')
        old = c.execute('SELECT * FROM entitlements WHERE id=?',(period['entitlement_id'],)).fetchone()
        minutes = max(0,period['minutes']-old['minutes'])
        tokens = max(0,period['tokens']-old['tokens'])
        if not minutes and not tokens:
            raise HTTPException(409,'本期额度已满，充值卡已保留')
        stamp, eid = now(), uid()
        if not period['starts'] <= stamp < period['ends']:
            raise HTTPException(409,'订阅周期已结束，请刷新后确认')
        # Outstanding reservations and refunds still settle against the old allocation.
        # The fresh allowance therefore cannot be credited twice by a late settlement.
        c.execute('UPDATE entitlements SET expires=?,order_id=NULL WHERE id=?',(stamp,old['id']))
        c.execute('''INSERT INTO entitlements(id,user_id,order_id,plan,minutes,tokens,requests,expires,created,kind)
                     VALUES(?,?,?,?,?,?,?,?,?,'subscription')''',
                  (eid,userid,old['order_id'],old['plan'],old['minutes']+minutes,old['tokens']+tokens,old['requests'],period['ends'],stamp))
        c.execute('UPDATE subscription_periods SET entitlement_id=? WHERE id=?',(eid,period['id']))
        c.execute('UPDATE billing_cycles SET entitlement_id=? WHERE order_id=? AND cycle=?',(eid,period['order_id'],period['cycle']))
        c.execute('UPDATE refill_cards SET used=?,period_id=?,added_minutes=?,added_tokens=? WHERE id=?',
                  (stamp,period['id'],minutes,tokens,card_id))
        return {'used':stamp,'added_minutes':minutes,'added_tokens':tokens}
