#!/usr/bin/env python3
"""Grant local evaluation credits; run only as an administrator."""
import argparse
from dotenv import load_dotenv
load_dotenv('.env')
from app.db import db, init
from app.core import uid, now, expiry

def main():
    parser=argparse.ArgumentParser(description='为指定账号发放测试额度；仅供管理员在服务器执行')
    parser.add_argument('email');parser.add_argument('--minutes',type=int,default=30);parser.add_argument('--requests',type=int,default=20);parser.add_argument('--days',type=int,default=30)
    a=parser.parse_args()
    if min(a.minutes,a.requests,a.days)<0 or a.days==0: parser.error('额度不能为负，有效期必须大于零')
    init()
    with db() as c:
        user=c.execute('SELECT id FROM users WHERE email=?',(a.email.strip().lower(),)).fetchone()
        if not user: parser.error('账号不存在，请先注册')
        c.execute('INSERT INTO entitlements(id,user_id,order_id,plan,minutes,requests,expires,created,tokens) VALUES(?,?,?,?,?,?,?,?,?)',(uid(),user['id'],None,'管理员测试额度',a.minutes,a.requests,expiry(a.days),now(),a.requests*34200))
    print('测试额度已发放')
if __name__=='__main__': main()
