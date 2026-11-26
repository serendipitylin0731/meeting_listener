import base64, json, os, re
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlencode, urlparse
from zoneinfo import ZoneInfo
import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from .core import uid, now

PLANS={
 'starter':{'name':'轻量包','price':990,'minutes':60,'requests':50,'days':365},
 'standard':{'name':'标准包','price':2990,'minutes':240,'requests':200,'days':365},
 'pro':{'name':'专业包','price':7990,'minutes':900,'requests':600,'days':365},
 'month':{'name':'个人月卡','price':2990,'minutes':300,'requests':200,'days':30,'months':1},
 'team':{'name':'高额度月卡','price':9990,'minutes':1200,'requests':800,'days':30,'months':1},
 'year':{'name':'个人年卡','price':29900,'minutes':300,'requests':200,'days':365,'months':12},
}
# Enable only during payment integration testing; existing order snapshots remain valid after removal.
if os.getenv('ENABLE_TEST_PLAN','').strip().lower() in ('1','true','yes'):
    PLANS={'test99':{'name':'临时支付测试包','price':99,'minutes':5,'requests':5,'days':365},**PLANS}
PRODUCTION_GATEWAY='https://openapi.alipay.com/gateway.do'
SANDBOX_GATEWAY='https://openapi-sandbox.dl.alipaydev.com/gateway.do'

def gateway_url(): return os.getenv('ALIPAY_GATEWAY',PRODUCTION_GATEWAY).strip()
def sandbox_mode(): return gateway_url()==SANDBOX_GATEWAY

def canonical(p,notify=False):
    ignored={'sign'} | ({'sign_type'} if notify else set())
    return '&'.join(f'{k}={p[k]}' for k in sorted(p) if k not in ignored and p[k] not in (None,''))

def enabled():
    if not all(os.getenv(k) for k in ('ALIPAY_APP_ID','ALIPAY_PRIVATE_KEY_PATH','ALIPAY_PUBLIC_KEY_PATH','PUBLIC_BASE_URL')): return False
    gateway=gateway_url()
    if gateway not in (PRODUCTION_GATEWAY,SANDBOX_GATEWAY): return False
    base=urlparse(os.environ['PUBLIC_BASE_URL'])
    if not base.hostname or base.query or base.fragment or base.username or base.password: return False
    local=base.hostname in ('localhost','127.0.0.1','::1')
    if sandbox_mode():
        if not (base.scheme=='https' or (base.scheme=='http' and local)): return False
    else:
        if base.scheme!='https' or local or not re.fullmatch(r'2088\d{12}',os.getenv('ALIPAY_SELLER_ID','')): return False
    try:
        private=serialization.load_pem_private_key(Path(os.environ['ALIPAY_PRIVATE_KEY_PATH']).read_bytes(),None)
        public=serialization.load_pem_public_key(Path(os.environ['ALIPAY_PUBLIC_KEY_PATH']).read_bytes())
        if not isinstance(private,rsa.RSAPrivateKey) or not isinstance(public,rsa.RSAPublicKey): return False
        if private.key_size<2048 or public.key_size<2048: return False
        # When the developer's application public key is available, verify the pair.
        if os.getenv('AIPAY_APP_ID')==os.getenv('ALIPAY_APP_ID') and os.getenv('AIPAY_PUBLIC_KEY'):
            app_public=serialization.load_der_public_key(base64.b64decode(''.join(os.environ['AIPAY_PUBLIC_KEY'].split()),validate=True))
            if private.public_key().public_numbers()!=app_public.public_numbers(): return False
    except Exception: return False
    return True

def current_config():
    return {'payment_app_id':os.environ.get('ALIPAY_APP_ID',''), 'payment_gateway':gateway_url(), 'seller_id':os.environ.get('ALIPAY_SELLER_ID','')}

def order_matches_config(order):
    config=current_config()
    # Orders created before environment snapshots cannot safely be retried or reconciled.
    return all((order[k] or '')==v for k,v in config.items()) and bool(order['payment_app_id']) and bool(order['payment_gateway'])

def signed_params(method,biz,**extra):
    params={'app_id':os.environ['ALIPAY_APP_ID'],'method':method,'format':'JSON','charset':'utf-8','sign_type':'RSA2','timestamp':datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M:%S'),'version':'1.0','biz_content':json.dumps(biz,ensure_ascii=False,separators=(',',':')),**extra}
    key=serialization.load_pem_private_key(Path(os.environ['ALIPAY_PRIVATE_KEY_PATH']).read_bytes(),password=None)
    params['sign']=base64.b64encode(key.sign(canonical(params).encode(),padding.PKCS1v15(),hashes.SHA256())).decode()
    return params

def payment_url(order):
    if not enabled(): raise RuntimeError('支付宝尚未配置')
    order=dict(order)
    plan=json.loads(order['plan_snapshot']) if order.get('plan_snapshot') else PLANS[order['plan']]
    base=os.environ['PUBLIC_BASE_URL'].rstrip('/')
    biz={'out_trade_no':order['id'],'product_code':'FAST_INSTANT_TRADE_PAY','total_amount':f'{Decimal(order["amount"])/100:.2f}','subject':'EvidenceFlow '+plan['name']}
    params=signed_params('alipay.trade.page.pay',biz,notify_url=base+'/api/payments/alipay/notify',return_url=base+'/?payment=return&order='+order['id'])
    return gateway_url()+'?'+urlencode(params)

def valid_signature(params):
    if not enabled() or params.get('sign_type')!='RSA2': return False
    try:
        key=serialization.load_pem_public_key(Path(os.environ['ALIPAY_PUBLIC_KEY_PATH']).read_bytes())
        key.verify(base64.b64decode(params['sign'],validate=True),canonical(params,True).encode(),padding.PKCS1v15(),hashes.SHA256())
        return True
    except Exception: return False

def apply_verified_trade(c,p,source):
    order=c.execute('SELECT * FROM orders WHERE id=?',(p.get('out_trade_no',''),)).fetchone()
    if not order or not order_matches_config(order): return False
    if p.get('trade_status') not in ('TRADE_SUCCESS','TRADE_FINISHED') or not p.get('trade_no'): return False
    expected=order['seller_id'] or ''
    if source=='notify' and expected and p.get('seller_id')!=expected: return False
    # Some signed query responses omit seller_id. The query is signed with the
    # same application bound to the original order; if returned, seller must match.
    if source=='query' and p.get('seller_id') and p.get('seller_id')!=expected: return False
    try:
        amount=Decimal(p.get('total_amount',''))
        if not amount.is_finite() or amount != Decimal(order['amount'])/100: return False
    except (InvalidOperation,TypeError,ValueError): return False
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

def apply_notification(c,p):
    if not valid_signature(p) or p.get('app_id')!=os.environ.get('ALIPAY_APP_ID'): return False
    # Refund and settlement notifications may refer to an earlier successful
    # payment. They must never be interpreted as a new delivery event.
    if any(str(p.get(k,'')).strip().lower() not in ('','null','none') for k in ('out_biz_no','gmt_refund')): return False
    if str(p.get('refund_fee','')).strip().lower() not in ('','null','none'):
        try:
            refund_amount=Decimal(p['refund_fee'])
            if not refund_amount.is_finite() or refund_amount!=0: return False
        except (InvalidOperation,TypeError,ValueError): return False
    if p.get('trade_status')=='TRADE_CLOSED':
        order=c.execute('SELECT * FROM orders WHERE id=?',(p.get('out_trade_no',''),)).fetchone()
        if not order or not order_matches_config(order): return False
        if order['seller_id'] and p.get('seller_id')!=order['seller_id']: return False
        try:
            amount=Decimal(p.get('total_amount',''))
            if not amount.is_finite() or amount!=Decimal(order['amount'])/100: return False
        except (InvalidOperation,TypeError,ValueError): return False
        # Paid-then-closed may be a refund; leave it for manual reconciliation.
        if order['status']=='paid': return False
        if order['status']=='closed': return True
        if order['status']!='pending': return False
        c.execute("UPDATE orders SET status='closed' WHERE id=? AND status='pending'",(order['id'],))
        return True
    return apply_verified_trade(c,p,'notify')

def _reject_duplicates(pairs):
    result={}
    for key,value in pairs:
        if key in result: raise ValueError('响应包含重复字段')
        result[key]=value
    return result

def verify_query_response(raw,charset='utf-8'):
    """Verify the exact JSON response node sent by Alipay, without reserializing it."""
    charset=charset.lower().replace('_','-')
    if charset not in ('utf-8','utf8','gbk','gb18030','gb2312'): raise ValueError('不支持的响应编码')
    text=raw.decode(charset);decoder=json.JSONDecoder(object_pairs_hook=_reject_duplicates)
    i=0
    def ws(n):
        while n<len(text) and text[n] in ' \r\n\t': n+=1
        return n
    i=ws(i)
    if i>=len(text) or text[i]!='{': raise ValueError('无效响应')
    i+=1; fields={}; signed=None
    while True:
        i=ws(i)
        if i<len(text) and text[i]=='}': i+=1;break
        key,i=decoder.raw_decode(text,i)
        if not isinstance(key,str) or key in fields: raise ValueError('无效响应字段')
        i=ws(i)
        if i>=len(text) or text[i]!=':': raise ValueError('无效响应')
        i=ws(i+1);start=i; value,i=decoder.raw_decode(text,i);fields[key]=value
        if key=='alipay_trade_query_response': signed=text[start:i].encode(charset)
        i=ws(i)
        if i<len(text) and text[i]==',': i+=1;continue
        if i<len(text) and text[i]=='}':i+=1;break
        raise ValueError('无效响应')
    if ws(i)!=len(text) or signed is None or not isinstance(fields.get('alipay_trade_query_response'),dict): raise ValueError('无效响应')
    key=serialization.load_pem_public_key(Path(os.environ['ALIPAY_PUBLIC_KEY_PATH']).read_bytes())
    key.verify(base64.b64decode(fields.get('sign',''),validate=True),signed,padding.PKCS1v15(),hashes.SHA256())
    return fields['alipay_trade_query_response']

async def query_transaction(order_id):
    if not enabled(): raise RuntimeError('支付配置未完成')
    params=signed_params('alipay.trade.query',{'out_trade_no':order_id})
    async with httpx.AsyncClient(timeout=15,follow_redirects=False) as client:
        response=await client.post(gateway_url(),data=params)
    if response.status_code!=200: raise RuntimeError('支付宝查单暂时不可用')
    data=verify_query_response(response.content,response.encoding or 'utf-8')
    if data.get('code')!='10000':
        # Query failure is not proof of non-payment and must not trigger delivery.
        return {'code':data.get('code'),'sub_code':data.get('sub_code')}
    if data.get('out_trade_no')!=order_id: raise ValueError('查单订单号不匹配')
    return data
