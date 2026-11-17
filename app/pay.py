import base64, json, os
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from .core import uid, now

# 仅销售一次性额度包，避免把普通支付误认为自动续费。
PLANS={
 'starter':{'name':'轻量包','price':990,'minutes':60,'requests':50,'days':365},
 'standard':{'name':'标准包','price':2990,'minutes':240,'requests':200,'days':365},
 'pro':{'name':'专业包','price':7990,'minutes':900,'requests':600,'days':365},
 'month':{'name':'个人月卡','price':2990,'minutes':300,'requests':200,'days':30,'months':1},
 'team':{'name':'高额度月卡','price':9990,'minutes':1200,'requests':800,'days':30,'months':1},
 'year':{'name':'个人年卡','price':29900,'minutes':300,'requests':200,'days':365,'months':12},
}

def canonical(p,notify=False):
    ignored={'sign'} | ({'sign_type'} if notify else set())
    return '&'.join(f'{k}={p[k]}' for k in sorted(p) if k not in ignored and p[k] not in (None,''))

def enabled():
    return all(os.getenv(k) for k in ('ALIPAY_APP_ID','ALIPAY_PRIVATE_KEY_PATH','ALIPAY_PUBLIC_KEY_PATH','PUBLIC_BASE_URL'))

def payment_url(order):
    if not enabled(): raise RuntimeError('支付宝尚未配置，请联系管理员完成商户接入')
    plan=PLANS[order['plan']]
    base=os.environ['PUBLIC_BASE_URL'].rstrip('/')
    params={'app_id':os.environ['ALIPAY_APP_ID'],'method':'alipay.trade.page.pay','format':'JSON','charset':'utf-8','sign_type':'RSA2','timestamp':datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M:%S'),'version':'1.0','notify_url':base+'/api/payments/alipay/notify','return_url':base+'/?payment=return','biz_content':json.dumps({'out_trade_no':order['id'],'product_code':'FAST_INSTANT_TRADE_PAY','total_amount':f'{order["amount"]/100:.2f}','subject':'EvidenceFlow '+plan['name']},ensure_ascii=False,separators=(',',':'))}
    key=serialization.load_pem_private_key(Path(os.environ['ALIPAY_PRIVATE_KEY_PATH']).read_bytes(),password=None)
    params['sign']=base64.b64encode(key.sign(canonical(params).encode(),padding.PKCS1v15(),hashes.SHA256())).decode()
    return os.getenv('ALIPAY_GATEWAY','https://openapi.alipay.com/gateway.do')+'?'+urlencode(params)

def valid_signature(params):
    if not enabled() or params.get('sign_type')!='RSA2': return False
    try:
        key=serialization.load_pem_public_key(Path(os.environ['ALIPAY_PUBLIC_KEY_PATH']).read_bytes())
        key.verify(base64.b64decode(params['sign'],validate=True),canonical(params,True).encode(),padding.PKCS1v15(),hashes.SHA256())
        return True
    except Exception: return False

def apply_notification(c,p):
    if not valid_signature(p) or p.get('app_id')!=os.environ.get('ALIPAY_APP_ID'): return False
    order=c.execute('SELECT * FROM orders WHERE id=?',(p.get('out_trade_no',''),)).fetchone()
    if not order or p.get('trade_status') not in ('TRADE_SUCCESS','TRADE_FINISHED') or not p.get('trade_no'): return False
    try:
        amount=Decimal(p.get('total_amount',''))
        if not amount.is_finite() or amount != Decimal(order['amount'])/100: return False
    except InvalidOperation: return False
    if order['status']=='paid': return order['trade_no']==p['trade_no']
    if order['status']!='pending': return False
    if c.execute('SELECT 1 FROM orders WHERE trade_no=? AND id<>?',(p['trade_no'],order['id'])).fetchone(): return False
    plan=json.loads(order['plan_snapshot']) if order['plan_snapshot'] else PLANS.get(order['plan'])
    if not plan: return False
    stamp=now()
    if plan.get('months'):
        from .core import add_months
        until=add_months(datetime.fromisoformat(stamp),1).isoformat()
    else: until=(datetime.now(timezone.utc)+timedelta(days=plan['days'])).isoformat()
    c.execute("UPDATE orders SET status='paid',trade_no=?,paid_at=? WHERE id=? AND status='pending'",(p['trade_no'],stamp,order['id']))
    entitlement=uid()
    c.execute('INSERT INTO entitlements VALUES(?,?,?,?,?,?,?,?)',(entitlement,order['user_id'],order['id'],order['plan'],plan['minutes'],plan['requests'],until,stamp))
    if plan.get('months'): c.execute('INSERT INTO billing_cycles VALUES(?,?,?)',(order['id'],0,entitlement))
    return True
