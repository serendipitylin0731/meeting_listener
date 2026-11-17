#!/usr/bin/env python3
"""Build a portable source and dependency archive without credentials or user data."""
import argparse, hashlib, os, tarfile, tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
INCLUDE=('README.md','TASK.md','requirements.txt','requirements.lock','.env.example','.gitignore','app','static','scripts','deploy','docs','vendor')

def clean(info):
    parts=Path(info.name).parts
    if any(p in ('__pycache__','.pytest_cache','.git','.venv') for p in parts): return None
    if info.name.endswith(('.pyc','.pyo')): return None
    if info.issym() or info.islnk(): raise ValueError('发布包不接受符号链接')
    return info

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',default='release/evidenceflow-app.tar.gz');a=p.parse_args()
    for arch in ('x86_64','aarch64'):
        for tool in ('ffmpeg','ffprobe'):
            if not (ROOT/'vendor'/'ffmpeg'/arch/tool).is_file(): raise SystemExit(f'缺少 {arch} 的 {tool}')
        if not any((ROOT/'vendor'/'wheels'/arch).glob('*.whl')): raise SystemExit(f'缺少 {arch} 的 Python 依赖包')
    out=(ROOT/a.output).resolve();out.parent.mkdir(parents=True,exist_ok=True)
    if out.exists(): raise SystemExit(f'输出文件已存在，不覆盖：{out}')
    fd,tmp=tempfile.mkstemp(prefix='.evidenceflow-release-',dir=out.parent);os.close(fd)
    try:
        with tarfile.open(tmp,'w:gz',compresslevel=5) as tar:
            for entry in INCLUDE:
                path=ROOT/entry
                if path.exists():tar.add(path,arcname='evidenceflow/'+entry,filter=clean)
        # Inspect names before publishing the artifact.
        with tarfile.open(tmp,'r:gz') as tar:
            names=tar.getnames()
            forbidden=('/.env','/.ssh-pass','/data/','/release/','/formal_app_private')
            if any(any(part in name for part in forbidden) and not name.endswith('/.env.example') for name in names):
                raise SystemExit('发布包包含受保护文件，已停止')
        os.replace(tmp,out)
        digest=hashlib.sha256()
        with out.open('rb') as f:
            for block in iter(lambda:f.read(1024*1024),b''):digest.update(block)
        print('发布包:',out,'\n大小:',out.stat().st_size,'字节\nSHA-256:',digest.hexdigest())
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
if __name__=='__main__':main()
