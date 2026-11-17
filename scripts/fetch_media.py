#!/usr/bin/env python3
"""Fetch pinned static FFmpeg tools for a release build; never touches the host PATH."""
import argparse, hashlib, os, shutil, tarfile, tempfile
from pathlib import Path
import httpx

ASSETS={
 'x86_64':('ffmpeg-n8.1.3-35-gf1acb0a266-linux64-gpl-8.1.tar.xz','18565f806f14e81508f6fcdcaf54c514e8ae6d5d16f775418096e6354961bf52'),
 'aarch64':('ffmpeg-n8.1.3-35-gf1acb0a266-linuxarm64-gpl-8.1.tar.xz','9b610fe63ab97c0b551deb23fd01bb9046eed3c139a8de2df4e513495c5620ae'),
}
BASE='https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/autobuild-2026-11-16-15-29/'
ROOT=Path(__file__).resolve().parent.parent

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('arch',choices=ASSETS)
    args=parser.parse_args();name,expected=ASSETS[args.arch]
    dest=ROOT/'vendor'/'ffmpeg'/args.arch;dest.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='ef-ffmpeg-') as tmp:
        archive=Path(tmp)/name;digest=hashlib.sha256()
        with httpx.stream('GET',BASE+name,follow_redirects=True,timeout=120) as response:
            response.raise_for_status()
            with archive.open('wb') as output:
                for chunk in response.iter_bytes(1024*1024):
                    digest.update(chunk);output.write(chunk)
        if digest.hexdigest()!=expected: raise SystemExit('下载文件 SHA-256 与锁定版本不符，请勿使用。')
        with tarfile.open(archive,'r:xz') as tar:
            for name in ('ffmpeg','ffprobe'):
                matches=[m for m in tar.getmembers() if m.isfile() and m.name.endswith('/bin/'+name)]
                if len(matches)!=1 or matches[0].size>350*1024*1024: raise SystemExit('归档内工具文件不符合预期')
                source=tar.extractfile(matches[0]);target=Path(tmp)/name
                with target.open('wb') as out:shutil.copyfileobj(source,out)
                os.chmod(target,0o755);os.replace(target,dest/name)
        print(args.arch,'FFmpeg 和 FFprobe 下载并校验成功。')
if __name__=='__main__':main()
