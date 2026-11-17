"""Locate bundled, architecture-specific media tools or use system binaries."""
import os, platform, shutil
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent

def media_binary(name):
    if name not in ('ffmpeg','ffprobe'): raise ValueError('unknown media tool')
    override=os.getenv(name.upper()+'_PATH','').strip()
    if override: return override
    machine=platform.machine().lower()
    arch={'x86_64':'x86_64','amd64':'x86_64','aarch64':'aarch64','arm64':'aarch64'}.get(machine)
    if arch:
        bundled=ROOT/'vendor'/'ffmpeg'/arch/name
        if bundled.is_file() and os.access(bundled,os.X_OK): return str(bundled)
    return shutil.which(name) or name
