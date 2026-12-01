import os, sqlite3
from pathlib import Path
from contextlib import contextmanager

DATA = Path(os.getenv('DATA_DIR', './data')).resolve()
DATA.mkdir(parents=True, exist_ok=True)
DB = DATA / 'evidenceflow.sqlite3'

@contextmanager
def db():
    con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys=ON')
    con.execute('PRAGMA busy_timeout=30000')
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

def init():
    with db() as c:
        c.executescript('''
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,email TEXT UNIQUE NOT NULL,password TEXT NOT NULL,name TEXT NOT NULL,created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,expires TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS workspaces(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,name TEXT NOT NULL,description TEXT NOT NULL DEFAULT '',created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS meetings(id TEXT PRIMARY KEY,workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,title TEXT NOT NULL,description TEXT NOT NULL DEFAULT '',created TEXT NOT NULL,status TEXT NOT NULL DEFAULT '新建',audio_path TEXT,duration REAL,summary TEXT NOT NULL DEFAULT '',error TEXT);
        CREATE TABLE IF NOT EXISTS segments(id TEXT PRIMARY KEY,meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,start_ms INTEGER NOT NULL,end_ms INTEGER NOT NULL,speaker TEXT NOT NULL,text TEXT NOT NULL,original TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS summary_versions(id TEXT PRIMARY KEY,meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,content TEXT NOT NULL,created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS threads(id TEXT PRIMARY KEY,workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,title TEXT NOT NULL,meeting_id TEXT,created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY,thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,role TEXT NOT NULL,content TEXT NOT NULL,created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS proposals(id TEXT PRIMARY KEY,thread_id TEXT NOT NULL REFERENCES threads(id) ON DELETE CASCADE,meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,base_summary TEXT NOT NULL,content TEXT NOT NULL,status TEXT NOT NULL,created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),plan TEXT NOT NULL,amount INTEGER NOT NULL,status TEXT NOT NULL,trade_no TEXT,created TEXT NOT NULL,paid_at TEXT);
        CREATE TABLE IF NOT EXISTS payment_events(id TEXT PRIMARY KEY,order_id TEXT NOT NULL REFERENCES orders(id),kind TEXT NOT NULL,result TEXT NOT NULL,created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS entitlements(id TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),order_id TEXT UNIQUE REFERENCES orders(id),plan TEXT NOT NULL,minutes INTEGER NOT NULL,requests INTEGER NOT NULL,expires TEXT NOT NULL,created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,user_id TEXT NOT NULL,usage_id TEXT NOT NULL,status TEXT NOT NULL,created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS billing_cycles(order_id TEXT NOT NULL REFERENCES orders(id),cycle INTEGER NOT NULL,entitlement_id TEXT NOT NULL REFERENCES entitlements(id),PRIMARY KEY(order_id,cycle));
        CREATE TABLE IF NOT EXISTS usage(id TEXT PRIMARY KEY,user_id TEXT NOT NULL,kind TEXT NOT NULL,amount INTEGER NOT NULL,description TEXT NOT NULL,created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS usage_allocations(usage_id TEXT NOT NULL REFERENCES usage(id),entitlement_id TEXT NOT NULL REFERENCES entitlements(id),amount INTEGER NOT NULL,PRIMARY KEY(usage_id,entitlement_id));
        CREATE TABLE IF NOT EXISTS usage_refunds(usage_id TEXT PRIMARY KEY REFERENCES usage(id),amount REAL NOT NULL,created TEXT NOT NULL);
        ''')
        if 'original_path' not in {r['name'] for r in c.execute('PRAGMA table_info(meetings)')}:
            c.execute('ALTER TABLE meetings ADD COLUMN original_path TEXT')
        if 'plan_snapshot' not in {r['name'] for r in c.execute('PRAGMA table_info(orders)')}:
            c.execute('ALTER TABLE orders ADD COLUMN plan_snapshot TEXT')
        order_fields={r['name'] for r in c.execute('PRAGMA table_info(orders)')}
        for field in ('payment_app_id','payment_gateway','seller_id','last_checked'):
            if field not in order_fields:
                c.execute(f'ALTER TABLE orders ADD COLUMN {field} TEXT')
        job_fields={r['name'] for r in c.execute('PRAGMA table_info(jobs)')}
        if 'summary_state' not in job_fields:
            c.execute("ALTER TABLE jobs ADD COLUMN summary_state TEXT NOT NULL DEFAULT 'none'")
        if 'summary_usage_id' not in job_fields:
            c.execute('ALTER TABLE jobs ADD COLUMN summary_usage_id TEXT')
        entitlement_fields={r['name'] for r in c.execute('PRAGMA table_info(entitlements)')}
        if 'kind' not in entitlement_fields:
            c.execute("ALTER TABLE entitlements ADD COLUMN kind TEXT NOT NULL DEFAULT 'package'")
            c.execute("UPDATE entitlements SET kind='subscription' WHERE plan IN ('month','team','year') OR id IN (SELECT entitlement_id FROM billing_cycles)")
        if 'permanent' not in entitlement_fields:
            c.execute('ALTER TABLE entitlements ADD COLUMN permanent INTEGER NOT NULL DEFAULT 0')
            # Existing purchased usage packs gain permanent validity; monthly grants retain their dates.
            c.execute("UPDATE entitlements SET permanent=1,expires='9999-12-31T23:59:59+00:00' WHERE plan IN ('starter','standard','pro','test99') AND kind='package'")
        order_fields={r['name'] for r in c.execute('PRAGMA table_info(orders)')}
        if 'billing_kind' not in order_fields:
            c.execute("ALTER TABLE orders ADD COLUMN billing_kind TEXT NOT NULL DEFAULT 'package'")
            c.execute("UPDATE orders SET billing_kind='subscription' WHERE plan IN ('month','team','year')")
        for field in ('subscription_start','subscription_end'):
            if field not in order_fields: c.execute(f'ALTER TABLE orders ADD COLUMN {field} TEXT')
        c.executescript("""
        CREATE TABLE IF NOT EXISTS recordings(id TEXT PRIMARY KEY,meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,title TEXT NOT NULL,source_type TEXT NOT NULL,created TEXT NOT NULL,status TEXT NOT NULL DEFAULT '新建',audio_path TEXT,original_path TEXT,duration REAL,error TEXT,live_text TEXT NOT NULL DEFAULT '',transcript_kind TEXT NOT NULL DEFAULT 'none');
        CREATE TABLE IF NOT EXISTS recording_tags(recording_id TEXT NOT NULL REFERENCES recordings(id) ON DELETE CASCADE,tag TEXT NOT NULL,PRIMARY KEY(recording_id,tag));
        CREATE INDEX IF NOT EXISTS recordings_meeting ON recordings(meeting_id);
        CREATE INDEX IF NOT EXISTS recording_tags_tag ON recording_tags(tag);
        """)
        if 'summary_stale' not in {r['name'] for r in c.execute('PRAGMA table_info(meetings)')}:
            c.execute('ALTER TABLE meetings ADD COLUMN summary_stale INTEGER NOT NULL DEFAULT 0')
        for table in ('segments','jobs'):
            if 'recording_id' not in {r['name'] for r in c.execute(f'PRAGMA table_info({table})')}:
                c.execute(f'ALTER TABLE {table} ADD COLUMN recording_id TEXT REFERENCES recordings(id) ON DELETE CASCADE')
        # Stable legacy IDs preserve old signed audio URLs and original PCM paths.
        for m in c.execute("SELECT * FROM meetings WHERE audio_path IS NOT NULL OR status='录音中' OR EXISTS (SELECT 1 FROM segments s WHERE s.meeting_id=meetings.id AND s.recording_id IS NULL)").fetchall():
            if c.execute('SELECT 1 FROM recordings WHERE meeting_id=?',(m['id'],)).fetchone():continue
            has_segments=bool(c.execute('SELECT 1 FROM segments WHERE meeting_id=?',(m['id'],)).fetchone())
            c.execute('INSERT INTO recordings(id,meeting_id,title,source_type,created,status,audio_path,original_path,duration,error,transcript_kind) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(m['id'],m['id'],m['title'],'live' if m['status']=='录音中' or (m['original_path'] or '').endswith('.pcm') else 'upload',m['created'],m['status'],m['audio_path'],m['original_path'],m['duration'],m['error'],'final' if has_segments else 'none'))
            c.execute('UPDATE segments SET recording_id=? WHERE meeting_id=? AND recording_id IS NULL',(m['id'],m['id']))
            c.execute('UPDATE jobs SET recording_id=? WHERE meeting_id=? AND recording_id IS NULL',(m['id'],m['id']))
        c.execute('CREATE TABLE IF NOT EXISTS ai_settlements(usage_id TEXT PRIMARY KEY REFERENCES usage(id),tokens INTEGER NOT NULL)')
        if 'tokens' not in {r['name'] for r in c.execute('PRAGMA table_info(entitlements)')}:
            c.execute('ALTER TABLE entitlements ADD COLUMN tokens INTEGER NOT NULL DEFAULT 0')
            c.execute('UPDATE entitlements SET tokens=CAST(ROUND(requests*34200) AS INTEGER)')
            c.execute("UPDATE usage_allocations SET amount=amount*34200 WHERE usage_id IN (SELECT id FROM usage WHERE kind='requests')")
            c.execute("UPDATE usage_refunds SET amount=amount*34200 WHERE usage_id IN (SELECT id FROM usage WHERE kind='requests')")
            c.execute("UPDATE usage SET amount=amount*34200,kind='tokens' WHERE kind='requests'")
        c.execute('CREATE UNIQUE INDEX IF NOT EXISTS orders_trade_no_unique ON orders(trade_no) WHERE trade_no IS NOT NULL')
        c.executescript('''
        CREATE TABLE IF NOT EXISTS subscription_periods(id TEXT PRIMARY KEY,order_id TEXT NOT NULL REFERENCES orders(id),cycle INTEGER NOT NULL,user_id TEXT NOT NULL REFERENCES users(id),plan_snapshot TEXT NOT NULL,starts TEXT NOT NULL,ends TEXT NOT NULL,price_cents REAL NOT NULL,minutes REAL NOT NULL,tokens REAL NOT NULL,entitlement_id TEXT REFERENCES entitlements(id),retired INTEGER NOT NULL DEFAULT 0,revision INTEGER NOT NULL DEFAULT 0,UNIQUE(order_id,cycle));
        CREATE TABLE IF NOT EXISTS checkout_quotes(id TEXT PRIMARY KEY,actor_id TEXT NOT NULL REFERENCES users(id),user_id TEXT NOT NULL REFERENCES users(id),plan TEXT NOT NULL,mode TEXT NOT NULL,amount INTEGER NOT NULL,snapshot TEXT NOT NULL,expires TEXT NOT NULL,order_id TEXT REFERENCES orders(id));
        ''')
        if 'actor_id' not in {r['name'] for r in c.execute('PRAGMA table_info(usage)')}:
            c.execute('ALTER TABLE usage ADD COLUMN actor_id TEXT')
        if 'fulfillment_note' not in {r['name'] for r in c.execute('PRAGMA table_info(orders)')}:
            c.execute('ALTER TABLE orders ADD COLUMN fulfillment_note TEXT')
        if 'payment_expires' not in {r['name'] for r in c.execute('PRAGMA table_info(orders)')}:
            c.execute('ALTER TABLE orders ADD COLUMN payment_expires TEXT')
        if 'creator_id' not in {r['name'] for r in c.execute('PRAGMA table_info(threads)')}:
            c.execute('ALTER TABLE threads ADD COLUMN creator_id TEXT')
        c.executescript('''
        CREATE INDEX IF NOT EXISTS periods_wallet_time ON subscription_periods(user_id,retired,starts,ends);
        CREATE INDEX IF NOT EXISTS orders_wallet_pending ON orders(user_id,status,payment_expires);
        CREATE INDEX IF NOT EXISTS entitlements_wallet_time ON entitlements(user_id,expires,created);
        CREATE INDEX IF NOT EXISTS threads_meeting_creator ON threads(meeting_id,creator_id);
        ''')
        for name,definition in {'developer':'INTEGER NOT NULL DEFAULT 0','disabled':'INTEGER NOT NULL DEFAULT 0'}.items():
            if name not in {r['name'] for r in c.execute('PRAGMA table_info(users)')}:c.execute(f'ALTER TABLE users ADD COLUMN {name} {definition}')
        if 'unlimited' not in {r['name'] for r in c.execute('PRAGMA table_info(usage)')}:c.execute('ALTER TABLE usage ADD COLUMN unlimited INTEGER NOT NULL DEFAULT 0')
        recording_fields={r['name'] for r in c.execute('PRAGMA table_info(recordings)')}
        for name,definition in {'summary':"TEXT NOT NULL DEFAULT ''",'summary_stale':'INTEGER NOT NULL DEFAULT 0'}.items():
            if name not in recording_fields:c.execute(f'ALTER TABLE recordings ADD COLUMN {name} {definition}')
        if 'speaker_id' not in {r['name'] for r in c.execute('PRAGMA table_info(segments)')}:
            c.execute("ALTER TABLE segments ADD COLUMN speaker_id TEXT NOT NULL DEFAULT ''")
            c.execute("UPDATE segments SET speaker_id='legacy:' || speaker WHERE speaker LIKE '发言人 %'")
        if 'speaker_override' not in {r['name'] for r in c.execute('PRAGMA table_info(segments)')}:c.execute('ALTER TABLE segments ADD COLUMN speaker_override INTEGER NOT NULL DEFAULT 0')
        for name in ('qa_context','qa_fingerprint'):
            if name not in {r['name'] for r in c.execute('PRAGMA table_info(meetings)')}:c.execute(f"ALTER TABLE meetings ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")
        c.executescript("""
        CREATE TABLE IF NOT EXISTS recording_speakers(recording_id TEXT NOT NULL REFERENCES recordings(id) ON DELETE CASCADE,speaker_id TEXT NOT NULL,name TEXT NOT NULL,PRIMARY KEY(recording_id,speaker_id));
        CREATE TABLE IF NOT EXISTS recording_summary_versions(id TEXT PRIMARY KEY,recording_id TEXT NOT NULL REFERENCES recordings(id) ON DELETE CASCADE,content TEXT NOT NULL,created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS meeting_shares(id TEXT PRIMARY KEY,meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,code_hash TEXT NOT NULL UNIQUE,created TEXT NOT NULL,expires TEXT NOT NULL,revoked INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS share_sessions(id TEXT PRIMARY KEY,share_id TEXT NOT NULL REFERENCES meeting_shares(id) ON DELETE CASCADE,expires TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS admin_audit(id TEXT PRIMARY KEY,actor_id TEXT NOT NULL REFERENCES users(id),target_id TEXT NOT NULL REFERENCES users(id),action TEXT NOT NULL,details TEXT NOT NULL,created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS admin_grants(request_key TEXT PRIMARY KEY,actor_id TEXT NOT NULL REFERENCES users(id),target_id TEXT NOT NULL REFERENCES users(id),entitlement_id TEXT NOT NULL REFERENCES entitlements(id),minutes REAL NOT NULL,tokens INTEGER NOT NULL,reason TEXT NOT NULL,created TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS user_numbers(
            number INTEGER PRIMARY KEY AUTOINCREMENT CHECK(number BETWEEN 10000000 AND 99999999),
            user_id TEXT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE
        );
        INSERT INTO sqlite_sequence(name,seq) SELECT 'user_numbers',9999999
            WHERE NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name='user_numbers');
        CREATE TRIGGER IF NOT EXISTS assign_user_number AFTER INSERT ON users BEGIN
            INSERT INTO user_numbers(user_id) VALUES(NEW.id);
        END;
        INSERT INTO user_numbers(user_id) SELECT id FROM users
            WHERE NOT EXISTS(SELECT 1 FROM user_numbers n WHERE n.user_id=users.id) ORDER BY created,id;
        CREATE TABLE IF NOT EXISTS admin_benefits(
            request_key TEXT PRIMARY KEY, actor_id TEXT NOT NULL REFERENCES users(id),
            user_id TEXT NOT NULL REFERENCES users(id), payload TEXT NOT NULL, result TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS refill_cards(
            id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
            issue_key TEXT NOT NULL REFERENCES admin_benefits(request_key), created TEXT NOT NULL,
            used TEXT, period_id TEXT REFERENCES subscription_periods(id), added_minutes REAL, added_tokens REAL
        );
        CREATE INDEX IF NOT EXISTS refill_inventory ON refill_cards(user_id,used,created,id);
        CREATE TABLE IF NOT EXISTS user_avatars(user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,version TEXT NOT NULL,png BLOB NOT NULL);
        CREATE TABLE IF NOT EXISTS friendships(
            id INTEGER PRIMARY KEY, low_uid TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            high_uid TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, requester TEXT NOT NULL,
            accepted INTEGER NOT NULL DEFAULT 0 CHECK(accepted IN (0,1)), UNIQUE(low_uid,high_uid),
            CHECK(low_uid < high_uid AND requester IN (low_uid,high_uid))
        );
        CREATE INDEX IF NOT EXISTS friendship_high ON friendships(high_uid);
        CREATE TABLE IF NOT EXISTS friend_messages(
            id INTEGER PRIMARY KEY AUTOINCREMENT, friendship_id INTEGER NOT NULL REFERENCES friendships(id) ON DELETE CASCADE,
            sender TEXT NOT NULL REFERENCES users(id), request_key TEXT NOT NULL,
            kind TEXT NOT NULL CHECK(kind IN ('text','meeting','recording')), body TEXT NOT NULL,
            resource_id TEXT, created TEXT NOT NULL, UNIQUE(friendship_id,sender,request_key)
        );
        CREATE INDEX IF NOT EXISTS friend_message_history ON friend_messages(friendship_id,id);
        CREATE TABLE IF NOT EXISTS billing_welcomes(user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS schema_changes(version TEXT PRIMARY KEY,created TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS shares_meeting ON meeting_shares(meeting_id);
        """)
        from .retirements import retire_enterprise
        retire_enterprise(c)
        from .subscriptions import migrate_periods
        migrate_periods(c)
