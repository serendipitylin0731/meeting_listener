"""Administrator totals for sold allowances and remaining user balances."""
from decimal import Decimal

from .catalog import TOKENS_PER_POINT, order_plan, token_quota
from .core import now
from .db import db
from .pay import SANDBOX_GATEWAY

# Peak output CNY per million tokens, the upper rate for a token of unknown type.
PEAK_OUTPUT_RATES = {
    'deepseek-flash': 8, 'deepseek-v4-flash': 8, 'deepseek-v4-flash-vision': 8,
    'deepseek-v4-pro': 27,
}


def quota_report(model):
    buckets = {key: [0, 0] for key in (
        'sold_package', 'sold_subscription', 'available_package', 'available_subscription', 'scheduled_subscription'
    )}
    unresolved = 0
    with db() as c:
        c.execute('BEGIN')
        stamp = now()
        for row in c.execute('''SELECT plan, plan_snapshot, COUNT(*) purchases FROM orders
                WHERE status='paid' AND amount>0 AND (payment_gateway IS NULL OR payment_gateway!=?)
                GROUP BY plan, plan_snapshot''', (SANDBOX_GATEWAY,)):
            plan = order_plan(row)
            if not plan:
                unresolved += row['purchases']
                continue
            months = plan.get('months', 0)
            change = plan.get('_fulfillment', {})
            if change.get('mode') == 'upgrade':
                minutes, tokens = change['add_minutes'], change['add_tokens']
            else:
                minutes = plan['minutes'] * (months or 1)
                tokens = token_quota(plan) * (months or 1)
            bucket = buckets['sold_subscription' if months else 'sold_package']
            bucket[0] += minutes * row['purchases']
            bucket[1] += tokens * row['purchases']

        # Wallets create a subscription entitlement on first use in each month.
        # Unissued current periods already belong to the user. Future ones are separate.
        for key, minutes, tokens in c.execute('''
            WITH wallets AS (SELECT id FROM users WHERE developer=0 AND disabled=0),
            amounts(bucket, minutes, tokens) AS (
                SELECT 'available_' || e.kind, e.minutes, e.tokens
                  FROM entitlements e JOIN wallets w ON w.id=e.user_id
                 WHERE e.created<=:stamp AND e.expires>:stamp
                UNION ALL
                SELECT CASE WHEN p.starts>:stamp THEN 'scheduled_subscription' ELSE 'available_subscription' END,
                       COALESCE(e.minutes,p.minutes), COALESCE(e.tokens,p.tokens)
                  FROM subscription_periods p JOIN wallets w ON w.id=p.user_id
                  LEFT JOIN entitlements e ON e.id=p.entitlement_id
                 WHERE p.retired=0 AND p.ends>:stamp AND (p.starts>:stamp OR p.entitlement_id IS NULL)
            )
            SELECT bucket,SUM(minutes),SUM(tokens) FROM amounts GROUP BY bucket
        ''', {'stamp': stamp}):
            buckets[key] = [minutes, tokens]

    rate = PEAK_OUTPUT_RATES.get(model)
    per_token = Decimal(rate) / 1_000_000 if rate is not None else None
    return {
        'buckets': {key: {'minutes': minutes, 'ai_cny': format(Decimal(str(tokens)) * per_token, 'f')
                          if per_token is not None else None} for key, (minutes, tokens) in buckets.items()},
        'cny_per_point': format(per_token * TOKENS_PER_POINT, 'f').rstrip('0') if per_token is not None else None,
        'unresolved_orders': unresolved,
    }
