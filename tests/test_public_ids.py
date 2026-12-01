from concurrent.futures import ThreadPoolExecutor

from test_app import db
from app import db as database
from app import public_ids
from app.core import public_uid


def add(c, account, email, developer=0):
    c.execute("INSERT INTO users(id,email,password,name,created,developer) VALUES(?,?,'','test','2026',?)",
              (account, email, developer))


def test_email_uid_migration_and_concurrent_collisions(tmp_path, monkeypatch):
    monkeypatch.setattr(database, 'DB', tmp_path/'uid.sqlite')
    database.init()
    with db() as c:
        add(c, 'owner', public_ids.OWNER_EMAIL, 1)
        add(c, 'friend', 'a@example.test')
        c.execute("INSERT INTO friendships(low_uid,high_uid,requester,accepted) VALUES('friend','owner','friend',1)")
        c.execute("INSERT INTO friend_messages(friendship_id,sender,request_key,kind,body,created) VALUES(1,'owner','key','text','hello','2026')")
        c.execute("DELETE FROM schema_changes WHERE version='email-based-public-uids-v1'")
        for trigger in ('assign_user_number', 'owner_user_number'):
            c.execute(f'DROP TRIGGER {trigger}')
        c.execute('DROP TABLE user_numbers')
        c.execute('DROP TABLE retired_user_numbers')
        c.execute('CREATE TABLE user_numbers(number INTEGER PRIMARY KEY AUTOINCREMENT,user_id TEXT UNIQUE)')
        c.executemany('INSERT INTO user_numbers VALUES(?,?)', [(10000000,'owner'),(10000001,'friend')])
    assert public_ids.email_seed(' A@EXAMPLE.TEST ') == public_ids.email_seed('a@example.test')
    monkeypatch.setattr(public_ids,'email_seed',lambda email: 99999999)
    database.init()
    database.init()
    with db() as c:
        assert public_uid(c,'owner') == '00000000'
        assert public_uid(c,'friend') == '99999999'
        assert c.execute("SELECT user_id FROM retired_user_numbers WHERE number='10000001'").fetchone()[0] == 'friend'
        assert c.execute('SELECT body FROM friend_messages JOIN friendships ON friendships.id=friendship_id WHERE accepted=1').fetchone()[0] == 'hello'
        assert not c.execute('PRAGMA foreign_key_check').fetchall()
    def signup(i):
        with db() as c:
            add(c,str(i),f'{i}@example.test', i == 1)
            return public_uid(c,str(i))
    with ThreadPoolExecutor(2) as pool:
        assert set(pool.map(signup,[1,2])) == {'00000001','00000002'}
    with db() as c:
        c.execute("UPDATE users SET developer=0 WHERE id='owner'")
        assert public_uid(c,'owner') == '00000003'
        c.execute("UPDATE users SET developer=1 WHERE id='owner'")
        assert public_uid(c,'owner') == '00000000'
        monkeypatch.setattr(public_ids,'email_seed',lambda email: 10000000)
        add(c,'after','after@example.test')
        assert public_uid(c,'after') == '10000002'
