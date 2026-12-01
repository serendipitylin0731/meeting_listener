"""Download a meeting or recording summary as Markdown or a Word document."""
import io
import re
import zipfile
from typing import Literal
from urllib.parse import quote
from xml.etree import ElementTree as ET

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from .core import own_meeting, user
from .db import db
from .records import meeting_segments, own_recording
from .sharing import share_for

router = APIRouter()
Format = Literal['md', 'docx']
WORD_TYPE = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
ET.register_namespace('w', W[1:-1])


def word_document(markdown):
    root = ET.Element(W + 'document')
    body = ET.SubElement(root, W + 'body')
    for line in markdown.splitlines():
        line = re.sub(r'[^\x09\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]', '', line)
        heading = re.match(r'^(#{1,6})\s+(.*)', line)
        text = heading[2] if heading else re.sub(r'^[-*] ', '• ', line)
        paragraph = ET.SubElement(body, W + 'p')
        for span in re.split(r'(\*\*[^*]+\*\*)', text):
            run = ET.SubElement(paragraph, W + 'r')
            bold = span.startswith('**') and span.endswith('**') and len(span) > 4
            if heading or bold:
                props = ET.SubElement(run, W + 'rPr')
                ET.SubElement(props, W + 'b')
                if heading:
                    ET.SubElement(props, W + 'sz', {W + 'val': str(max(24, 38-2*len(heading[1])))})
            ET.SubElement(run, W + 't', {'{http://www.w3.org/XML/1998/namespace}space':'preserve'}).text = span[2:-2] if bold else span
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as output:
        output.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        output.writestr('_rels/.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        output.writestr('word/document.xml', ET.tostring(root, encoding='utf-8', xml_declaration=True))
    return buf.getvalue()


def download(record, segments, fmt):
    if not record['summary']:
        raise HTTPException(404, '暂无纪要')
    citations = {}
    for seg in segments:
        key = seg['id'][:8]
        label = seg['recording_title'].strip() or key
        seconds = seg['start_ms'] // 1000
        citations[key] = None if key in citations else f'[{label} {seconds//60:02}:{seconds%60:02}]'
    content = re.sub(r'\[([a-f0-9]{8})[^\]\n]{0,120}\]', lambda m: citations.get(m[1]) or m[0], record['summary'])
    filename = re.sub(r'[\x00-\x1f/\\:*?"<>|]', '_', record['title']).strip()[:100] or record['id'][:8]
    headers = {'Content-Disposition': "attachment; filename*=UTF-8''"+quote(f'{filename}-纪要.{fmt}',safe=''),
               'Cache-Control':'private, no-store'}
    if fmt == 'docx':
        return Response(word_document(content), media_type=WORD_TYPE, headers=headers)
    return Response(content, media_type='text/markdown', headers=headers)


@router.get('/api/meetings/{mid}/summary/export/{fmt}')
def meeting_export(mid: str, fmt: Format, u=Depends(user)):
    with db() as c:
        return download(own_meeting(c, mid, u['id']), meeting_segments(c, mid), fmt)


@router.get('/api/recordings/{rid}/summary/export/{fmt}')
def recording_export(rid: str, fmt: Format, u=Depends(user)):
    with db() as c:
        r = own_recording(c, rid, u['id'])
        return download(r, [s for s in meeting_segments(c, r['meeting_id']) if s['recording_id']==rid], fmt)


@router.get('/api/shared/{sid}/summary/export/{fmt}')
def shared_export(sid: str, fmt: Format, request: Request, recording_id: str | None = None):
    with db() as c:
        mid = share_for(c, request, sid)['meeting_id']
        segments = meeting_segments(c, mid)
        if recording_id:
            r = c.execute('SELECT * FROM recordings WHERE meeting_id=? AND id=?', (mid, recording_id)).fetchone()
            if r is None:
                raise HTTPException(404, '录音不存在')
            return download(r, [s for s in segments if s['recording_id']==recording_id], fmt)
        return download(c.execute('SELECT * FROM meetings WHERE id=?', (mid,)).fetchone(), segments, fmt)
