"""Stable public identifiers. All account relationships keep their internal UUID."""
import hashlib

OWNER_EMAIL = 'serendipity_lin@sjtu.edu.cn'
RESERVED_UID = '00000000'
UID_SPACE = 100_000_000


def email_seed(email):
    normalized = email.strip().lower().encode('utf-8')
    return int.from_bytes(hashlib.sha256(normalized).digest(), 'big') % UID_SPACE


def allocate(c, user_id, email, developer):
    if developer and email.strip().lower() == OWNER_EMAIL:
        return RESERVED_UID
    first = email_seed(email) or 1
    candidate = first
    while True:
        number = f'{candidate:08d}'
        if not c.execute('''SELECT 1 FROM user_numbers WHERE number=? AND user_id<>?
                            UNION ALL SELECT 1 FROM retired_user_numbers WHERE number=? AND user_id<>?''',
                         (number, user_id, number, user_id)).fetchone():
            return number
        candidate = candidate % (UID_SPACE - 1) + 1
        if candidate == first:
            raise ValueError('UID 空间已满')


def migrate(c):
    version = 'email-based-public-uids-v1'
    c.execute('BEGIN IMMEDIATE')
    if c.execute('SELECT 1 FROM schema_changes WHERE version=?', (version,)).fetchone():
        return
    c.execute('''CREATE TABLE retired_user_numbers(
        number TEXT PRIMARY KEY NOT NULL, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE)''')
    c.execute('CREATE INDEX retired_numbers_by_user ON retired_user_numbers(user_id)')
    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='user_numbers'").fetchone():
        c.execute('DROP TRIGGER IF EXISTS assign_user_number')
        c.execute('INSERT INTO retired_user_numbers SELECT CAST(number AS TEXT),user_id FROM user_numbers')
        c.execute('DROP TABLE user_numbers')
    c.execute('''CREATE TABLE user_numbers(
        number TEXT PRIMARY KEY NOT NULL CHECK(length(number)=8 AND number NOT GLOB '*[^0-9]*'),
        user_id TEXT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE)''')
    for row in c.execute('SELECT id,email,developer FROM users ORDER BY created,id'):
        c.execute('INSERT INTO user_numbers VALUES(?,?)', (allocate(c, *row), row[0]))
    c.execute('''CREATE TRIGGER assign_user_number AFTER INSERT ON users BEGIN
        INSERT INTO user_numbers VALUES(next_public_uid(NEW.id,NEW.email,NEW.developer),NEW.id);
    END''')
    # Only a change in the designated owner's real role can change an existing UID.
    c.execute(f'''CREATE TRIGGER owner_user_number AFTER UPDATE OF developer ON users
        WHEN NEW.developer<>OLD.developer AND lower(trim(NEW.email))='{OWNER_EMAIL}'
        BEGIN
            INSERT OR IGNORE INTO retired_user_numbers SELECT number,user_id FROM user_numbers
                WHERE user_id=NEW.id AND number<>'00000000';
            UPDATE user_numbers SET number=next_public_uid(NEW.id,NEW.email,NEW.developer) WHERE user_id=NEW.id;
        END''')
    c.execute('INSERT INTO schema_changes VALUES(?,CURRENT_TIMESTAMP)', (version,))
