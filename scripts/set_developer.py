"""Set a registered account's developer flag locally; never by public signup."""
import argparse
from dotenv import load_dotenv
load_dotenv('.env')
from app.db import init,db
from app.admin import audit

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('email');p.add_argument('--revoke',action='store_true');a=p.parse_args();init()
    with db() as c:
        c.execute('BEGIN IMMEDIATE');u=c.execute('SELECT id FROM users WHERE email=?',(a.email.strip().lower(),)).fetchone()
        if not u:raise SystemExit('账号尚未注册；请先注册，再通过本机脚本授予权限。')
        c.execute('UPDATE users SET developer=?,disabled=0 WHERE id=?',(int(not a.revoke),u['id']));audit(c,u['id'],u['id'],'developer_role',{'enabled':not a.revoke,'source':'local_script'})
    print('开发者权限已更新，原密码保持不变。')
if __name__=='__main__':main()
