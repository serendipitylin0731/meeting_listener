#!/usr/bin/env python3
"""Create a local, permission-restricted deployment config and key bundle."""
import argparse,base64,io,os,re,tarfile,time
from pathlib import Path
from urllib.parse import urlparse
from dotenv import dotenv_values
from cryptography.hazmat.primitives import serialization

ROOT=Path(__file__).resolve().parent.parent

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',default='release/evidenceflow-private.tar')
    parser.add_argument('--base-url',default='https://www.serendipity-lin.cn')
    args=parser.parse_args();url=urlparse(args.base_url)
    if url.scheme!='https' or not url.hostname or url.query or url.fragment or url.path not in ('','/'):
        raise SystemExit('正式环境必须提供 HTTPS 网站根地址')
    v=dotenv_values(ROOT/'.env')
    required=('DEEPSEEK_API','DOUBAO_STREAM_API','DOUBAO_VOICE_API','ALIPAY_APP_ID','ALIPAY_SELLER_ID','ALIPAY_PRIVATE_KEY_PATH','ALIPAY_PUBLIC_KEY_PATH')
    if any(not (v.get(k) or '').strip() for k in required):raise SystemExit('本机 .env 中缺少必要配置，请检查键名')
    if not re.fullmatch(r'2088\d{12}',v['ALIPAY_SELLER_ID'].strip()):raise SystemExit('商家 PID 格式不正确')
    if v.get('ALIPAY_GATEWAY')!='https://openapi.alipay.com/gateway.do':raise SystemExit('当前网关不是支付宝正式网关')
    private_path=Path(v['ALIPAY_PRIVATE_KEY_PATH']);public_path=Path(v['ALIPAY_PUBLIC_KEY_PATH'])
    if not private_path.is_absolute():private_path=ROOT/private_path
    if not public_path.is_absolute():public_path=ROOT/public_path
    private=private_path.read_bytes();alipay_public=public_path.read_bytes()
    p=serialization.load_pem_private_key(private,None);serialization.load_pem_public_key(alipay_public)
    if v.get('AIPAY_APP_ID')==v['ALIPAY_APP_ID'] and v.get('AIPAY_PUBLIC_KEY'):
        expected=serialization.load_der_public_key(base64.b64decode(''.join(v['AIPAY_PUBLIC_KEY'].split()),validate=True))
        if p.public_key().public_numbers()!=expected.public_numbers():raise SystemExit('应用公钥与私钥不匹配')
    env={k:v[k].strip() for k in ('DEEPSEEK_API','DOUBAO_STREAM_API','DOUBAO_VOICE_API','ALIPAY_APP_ID','ALIPAY_SELLER_ID')}
    if v.get('DEEPSEEK_MODEL'):env['DEEPSEEK_MODEL']=v['DEEPSEEK_MODEL'].strip()
    if v.get('AIPAY_PUBLIC_KEY') and v.get('AIPAY_APP_ID')==v['ALIPAY_APP_ID']:
        env['AIPAY_APP_ID']=v['AIPAY_APP_ID'];env['AIPAY_PUBLIC_KEY']=v['AIPAY_PUBLIC_KEY']
    env.update(ALIPAY_PRIVATE_KEY_PATH='/opt/evidenceflow/keys/app_private.pem',ALIPAY_PUBLIC_KEY_PATH='/opt/evidenceflow/keys/alipay_public.pem',ALIPAY_GATEWAY='https://openapi.alipay.com/gateway.do',PUBLIC_BASE_URL=args.base_url.rstrip('/'),COOKIE_SECURE='true',DATA_DIR='/opt/evidenceflow/data')
    def quote(value):
        if '\n' in value or '\r' in value:raise ValueError('环境变量不允许包含换行')
        return "'"+value.replace('\\','\\\\').replace("'","\\'")+"'"
    config='\n'.join(k+'='+quote(value) for k,value in env.items())+'\n'
    out=(ROOT/args.output).resolve();out.parent.mkdir(parents=True,exist_ok=True);os.chmod(out.parent,0o700)
    fd=os.open(out,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    try:
        with os.fdopen(fd,'wb') as file,tarfile.open(fileobj=file,mode='w') as tar:
            for name,data in (('evidenceflow/.env',config.encode()),('evidenceflow/keys/app_private.pem',private),('evidenceflow/keys/alipay_public.pem',alipay_public)):
                info=tarfile.TarInfo(name);info.size=len(data);info.mode=0o600;info.mtime=int(time.time());tar.addfile(info,io.BytesIO(data))
    except Exception:
        out.unlink(missing_ok=True);raise
    print('已创建仅本地可读的敏感配置包:',out)
if __name__=='__main__':main()
