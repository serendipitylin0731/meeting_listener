"""Versioned, server-owned prices. Historical orders always keep their snapshots."""
import os

LEGACY_TOKEN_UNIT=34200
TOKENS_PER_POINT=1000

def token_quota(plan):return plan.get('tokens',plan.get('requests',0)*LEGACY_TOKEN_UNIT)

PERPETUAL_EXPIRY='9999-12-31T23:59:59+00:00'
LEGACY_PLANS={
 'starter':{'name':'轻量包','price':990,'minutes':60,'requests':50,'days':365},
 'standard':{'name':'标准包','price':2990,'minutes':240,'requests':200,'days':365},
 'pro':{'name':'专业包','price':7990,'minutes':900,'requests':600,'days':365},
 'month':{'name':'个人月卡','price':2990,'minutes':300,'requests':200,'days':30,'months':1},
 'team':{'name':'高额度月卡','price':9990,'minutes':1200,'requests':800,'days':30,'months':1},
 'year':{'name':'个人年卡','price':29900,'minutes':300,'requests':200,'days':365,'months':12},
}
TIERS={
 'lite':{'name':'轻享订阅','minutes':120,'tokens':160000,'ai_multiplier':1,'prices':{1:1990,6:10900,12:19900}},
 'standard':{'name':'标准订阅','minutes':360,'tokens':640000,'ai_multiplier':4,'prices':{1:4990,6:26900,12:49900}},
 'pro':{'name':'专业订阅','minutes':900,'tokens':1600000,'ai_multiplier':10,'prices':{1:9990,6:53900,12:99900}},
 'business':{'name':'企业基础订阅','minutes':3600,'tokens':6400000,'ai_multiplier':40,'seats':5,'prices':{1:39900,6:219900,12:399000}},
 'business_plus':{'name':'企业进阶订阅','minutes':14400,'tokens':25600000,'ai_multiplier':160,'seats':20,'prices':{1:149900,6:829900,12:1499000}},
}
PLANS={}
for tier,p in TIERS.items():
    for months,price in p['prices'].items():
        PLANS[f'sub_{tier}_{months}']={'name':p['name'],'kind':'subscription','tier':tier,'price':price,'minutes':p['minutes'],'tokens':p['tokens'],'ai_multiplier':p['ai_multiplier'],'months':months,'audience':'enterprise' if p.get('seats') else 'personal','seats':p.get('seats',1)}
PLANS.update({
 'pack_small':{'name':'轻量额度包','kind':'package','price':1990,'minutes':60,'tokens':80000,'permanent':True},
 'pack_medium':{'name':'标准额度包','kind':'package','price':5990,'minutes':240,'tokens':320000,'permanent':True},
 'pack_large':{'name':'专业额度包','kind':'package','price':19900,'minutes':900,'tokens':1200000,'permanent':True},
 'pack_business':{'name':'企业大额包','kind':'package','price':59900,'minutes':3000,'tokens':4000000,'permanent':True,'audience':'enterprise'},
})
if os.getenv('ENABLE_TEST_PLAN','').strip().lower() in ('1','true','yes'):
    PLANS={'test99':{'name':'临时支付测试包','kind':'package','price':99,'minutes':5,'tokens':171000,'permanent':True},**PLANS}

def order_plan(order):
    import json
    return json.loads(order['plan_snapshot']) if 'plan_snapshot' in order.keys() and order['plan_snapshot'] else LEGACY_PLANS.get(order['plan'],PLANS.get(order['plan']))
