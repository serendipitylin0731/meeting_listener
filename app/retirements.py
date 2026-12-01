"""One-way retirement of the old collaboration feature; preserve paid records."""
from datetime import datetime,timezone

def retire_enterprise(c):
    version='retire-enterprise-20261201'
    if c.execute('SELECT 1 FROM schema_changes WHERE version=?',(version,)).fetchone():return
    stamp=datetime.now(timezone.utc).isoformat()
    tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'organizations' in tables:
        for o in c.execute('SELECT * FROM organizations').fetchall():
            c.execute('UPDATE workspaces SET user_id=? WHERE id=?',(o['owner_id'],o['workspace_id']))
            c.execute('UPDATE checkout_quotes SET expires=? WHERE user_id=? AND order_id IS NULL',(stamp,o['wallet_user_id']))
            for table in ('orders','entitlements','usage','subscription_periods','checkout_quotes'):
                c.execute(f'UPDATE {table} SET user_id=? WHERE user_id=?',(o['owner_id'],o['wallet_user_id']))
            c.execute('UPDATE users SET disabled=1 WHERE id=?',(o['wallet_user_id'],))
            c.execute('DELETE FROM sessions WHERE user_id=?',(o['wallet_user_id'],))
        if 'organization_invites' in tables:c.execute('UPDATE organization_invites SET expires=?',(stamp,))
    c.execute('INSERT INTO schema_changes VALUES(?,?)',(version,stamp))
