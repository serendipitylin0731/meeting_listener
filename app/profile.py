"""User-editable profiles. The browser supplies a bounded square RGB thumbnail."""
import base64
import binascii
import struct
import zlib

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from .core import resolve_uid, uid, user
from .db import db

router = APIRouter()
SIDE = 96
RGB_LENGTH = SIDE * SIDE * 3


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=80)
    avatar_rgb: str | None = Field(default=None, max_length=RGB_LENGTH * 4 // 3)


def png_chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))


def thumbnail(encoded):
    try:
        pixels = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        pixels = b''
    if len(pixels) != RGB_LENGTH:
        raise HTTPException(400, '头像数据无效，请重新选择图片')
    stride = SIDE * 3
    scanlines = b''.join(b'\0' + pixels[i:i+stride] for i in range(0, RGB_LENGTH, stride))
    header = struct.pack('>IIBBBBB', SIDE, SIDE, 8, 2, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + png_chunk(b'IHDR', header) + png_chunk(b'IDAT', zlib.compress(scanlines)) + png_chunk(b'IEND', b'')


def avatar_version(c, userid):
    row = c.execute('SELECT version FROM user_avatars WHERE user_id=?', (userid,)).fetchone()
    return row[0] if row else None


@router.patch('/api/me/profile')
def update_profile(d: ProfileUpdate, u=Depends(user)):
    name = d.name.strip()
    if not name:
        raise HTTPException(400, '请输入昵称')
    image = thumbnail(d.avatar_rgb) if d.avatar_rgb else None
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('UPDATE users SET name=? WHERE id=?', (name, u['id']))
        if image:
            c.execute('INSERT OR REPLACE INTO user_avatars(user_id,version,png) VALUES(?,?,?)', (u['id'], uid(), image))
        elif d.avatar_rgb == '':
            c.execute('DELETE FROM user_avatars WHERE user_id=?', (u['id'],))
        return {'uid': u['uid'], 'name': name, 'avatar_version': avatar_version(c, u['id'])}


@router.get('/api/profiles/{userid}/avatar')
def avatar(userid: str, u=Depends(user)):
    with db() as c:
        userid = resolve_uid(c, userid)
        if userid != u['id'] and not c.execute(
            'SELECT 1 FROM friendships JOIN users ON users.id=? AND users.disabled=0 WHERE low_uid=? AND high_uid=?',
            (userid, *sorted((userid, u['id']))),
        ).fetchone():
            raise HTTPException(404, '头像不存在')
        row = c.execute('SELECT png FROM user_avatars WHERE user_id=?', (userid,)).fetchone()
        if not row:
            raise HTTPException(404, '头像不存在')
    return Response(row[0], media_type='image/png', headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})
