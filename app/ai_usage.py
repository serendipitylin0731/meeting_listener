"""Reserve bounded model spend, then settle provider-reported token usage."""
from contextvars import ContextVar
from .core import charge,restore_usage

MAX_CALL_TOKENS=34200
_current=ContextVar('ai_token_meter',default=None)

def record_tokens(prompt,completion):
    if not isinstance(prompt,int) or not isinstance(completion,int) or prompt<0 or completion<0 or prompt+completion>MAX_CALL_TOKENS:raise RuntimeError('AI 服务返回的用量无效')
    meter=_current.get()
    if meter is not None:meter['total']+=prompt+completion;meter['reported']=True

async def metered(func,*args,**kwargs):
    meter={'total':0,'reported':False};token=_current.set(meter)
    try:return await func(*args,**kwargs),meter['total'] if meter['reported'] else None
    finally:_current.reset(token)

def reserve_ai(c,userid,calls,description,actor_id=None):return charge(c,userid,'tokens',MAX_CALL_TOKENS*calls,description,actor_id)

def settle_ai(c,usage_id,actual):
    row=c.execute('SELECT amount FROM usage WHERE id=?',(usage_id,)).fetchone()
    if not row:raise RuntimeError('AI 预留记录不存在')
    if c.execute('SELECT 1 FROM ai_settlements WHERE usage_id=?',(usage_id,)).fetchone():return
    if actual is None:actual=row['amount']  # Only mocks/legacy providers without a meter use the safe reservation.
    if not 0<=actual<=row['amount']:raise RuntimeError('AI 用量超过预留上限')
    restore_usage(c,usage_id,row['amount']-actual)
    c.execute('INSERT INTO ai_settlements VALUES(?,?)',(usage_id,actual))
