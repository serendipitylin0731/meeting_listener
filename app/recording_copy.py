"""Copy immutable media, corrected segments and their references as one operation."""
import os
import re
import shutil
from contextlib import ExitStack

from fastapi import APIRouter, Depends, HTTPException

from .core import now, own_meeting, uid, user
from .db import DATA, db
from .records import Target, mark_changed, own_recording

router = APIRouter()


def duplicate_file(folder, name, rollback):
    if not name:
        return None
    source = DATA / folder / name
    destination = source.with_name(uid() + source.suffix)
    rollback.callback(destination.unlink, missing_ok=True)
    try:
        os.link(source, destination)
    except OSError:
        shutil.copyfile(source, destination)
    return destination.name


@router.post('/api/recordings/{rid}/copy')
def copy_recording(rid: str, target: Target, u=Depends(user)):
    mid = target.target_meeting_id
    with ExitStack() as rollback:
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            source = own_recording(c, rid, u['id'])
            own_meeting(c, mid, u['id'])
            if source['meeting_id'] == mid:
                raise HTTPException(400, '请选择另一场会议')
            if source['status'] in ('处理中', '录音中'):
                raise HTTPException(409, '请等待录音或转写完成后再复制')
            new_id = uid()
            segments = c.execute('SELECT * FROM segments WHERE recording_id=? ORDER BY rowid', (rid,)).fetchall()
            ids = {s['id']: uid() for s in segments}
            references = {old[:8]: new[:8] for old, new in ids.items()}
            def remap(text):
                return re.sub(r'\[([a-f0-9]{8})(?=\s|\])',
                              lambda m: '[' + references.get(m[1], m[1]), text)
            c.execute('''INSERT INTO recordings(id,meeting_id,title,source_type,created,status,audio_path,
                         original_path,duration,error,live_text,transcript_kind,summary,summary_stale)
                         VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                      (new_id, mid, source['title'], source['source_type'], now(), source['status'],
                       duplicate_file('audio', source['audio_path'], rollback),
                       duplicate_file('original', source['original_path'], rollback),
                       source['duration'], source['error'], source['live_text'], source['transcript_kind'],
                       remap(source['summary']), source['summary_stale']))
            c.executemany('''INSERT INTO segments(id,meeting_id,recording_id,start_ms,end_ms,speaker,
                             speaker_id,speaker_override,text,original) VALUES(?,?,?,?,?,?,?,?,?,?)''',
                          [(ids[s['id']], mid, new_id, s['start_ms'], s['end_ms'], s['speaker'],
                            s['speaker_id'], s['speaker_override'], s['text'], s['original']) for s in segments])
            c.execute('INSERT INTO recording_tags SELECT ?,tag FROM recording_tags WHERE recording_id=?', (new_id, rid))
            c.execute('INSERT INTO recording_speakers SELECT ?,speaker_id,name FROM recording_speakers WHERE recording_id=?', (new_id, rid))
            mark_changed(c, mid)
        rollback.pop_all()
    return {'id': new_id, 'meeting_id': mid}
