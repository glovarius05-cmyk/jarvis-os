import json
import os
import socket
import subprocess
from pathlib import Path
from threading import BoundedSemaphore
from time import monotonic

OFFICE_FORMATS={
    **dict.fromkeys('.doc .docx .docm .dot .dotx .odt .ott .fodt .rtf .html .htm .xhtml .wps .wpd .sxw'.split(),'fodt'),
    **dict.fromkeys('.xls .xlsx .xlsm .xlsb .ods .ots .fods .sxc'.split(),'fods'),
    **dict.fromkeys('.ppt .pptx .pptm .pps .ppsx .odp .otp .fodp .sxi'.split(),'fodp'),
    **dict.fromkeys('.odg .fodg .vsd .vsdx'.split(),'fodg'),
    '.pdf':'pdf',
}
PLAIN_FORMATS=set('.txt .md .markdown .rst .log .csv .tsv .json .jsonl .xml .yaml .yml .toml .ini .tex .srt .vtt .py .js .ts .css .sh .sql .java .kt .go .rs .c .cpp .h'.split())
SLOTS=BoundedSemaphore(2)
WORKER = Path("/opt/jarvis-libreoffice/extract_upload.py")

MAX_UPLOAD = 50 * 1024 * 1024
MAX_REPLY = 400001

def office_available():
    endpoint = os.environ.get("JARVIS_OFFICE_EXTRACT_SOCKET")
    if endpoint:
        return Path(endpoint).is_absolute() and Path(endpoint).is_socket()
    return os.geteuid() == 0 and WORKER.is_file() and Path("/usr/bin/systemd-run").is_file()

def _read_socket(endpoint, kind, ext, data):
    if not Path(endpoint).is_absolute() or len(data) > MAX_UPLOAD:
        return None, 'unreadable'
    header = (json.dumps({"kind": kind, "ext": ext}, ensure_ascii=True) + "\n").encode()
    if len(header) > 128:
        return None, 'unreadable'
    deadline = monotonic() + 27
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        def remaining():
            seconds = deadline - monotonic()
            if seconds <= 0:
                raise TimeoutError("Office conversion timed out")
            conn.settimeout(seconds)
        remaining()
        conn.connect(endpoint)
        remaining()
        conn.sendall(header)
        remaining()
        conn.sendall(data)
        conn.shutdown(socket.SHUT_WR)
        reply = bytearray()
        while len(reply) <= MAX_REPLY:
            remaining()
            chunk = conn.recv(min(65536, MAX_REPLY + 1 - len(reply)))
            if not chunk:
                break
            reply.extend(chunk)
    if reply == b'3':
        return None, 'no_text'
    if not reply or reply[0] != ord('0') or len(reply) > MAX_REPLY:
        return None, 'unreadable'
    value = reply[1:].decode('utf-8', errors='strict').strip()
    return (value[:100000], None) if value else (None, 'no_text')

def office_kind(ext, mime, data):
    if ext in OFFICE_FORMATS:
        return OFFICE_FORMATS[ext],ext
    if ext in PLAIN_FORMATS or mime.startswith('text/'):
        return 'plain','.txt'
    if data.startswith(b'%PDF-'): return 'pdf','.pdf'
    sample=data[:4096]
    try: probe=sample.decode('utf-8',errors='ignore') if len(sample)==4096 else sample.decode('utf-8')
    except UnicodeDecodeError: return None
    if probe and probe.strip() and all(c.isprintable() or c in (chr(9),chr(10),chr(13),chr(65279)) for c in probe) and not any(byte<32 and byte not in (9,10,13) for byte in sample): return 'plain','.txt'
    return None

def read_upload(kind, ext, data):
    if not SLOTS.acquire(timeout=3): return None,'busy'
    try:
        endpoint = os.environ.get("JARVIS_OFFICE_EXTRACT_SOCKET")
        if endpoint:
            return _read_socket(endpoint, kind, ext, data)
        if os.geteuid() != 0:
            return None, 'unreadable'
        props=['User=jarvis-office','Group=jarvis-office','ProtectHome=yes','ProtectSystem=strict','PrivateTmp=yes','PrivateNetwork=yes','PrivateDevices=yes','NoNewPrivileges=yes','RestrictAddressFamilies=AF_UNIX','ProtectKernelTunables=yes','ProtectControlGroups=yes','RestrictSUIDSGID=yes','LockPersonality=yes','MemoryMax=512M','TasksMax=48','CPUQuota=100%','RuntimeMaxSec=24','LimitFSIZE=64M','UMask=0077']
        command=['/usr/bin/systemd-run','--quiet','--collect','--wait','--pipe','--service-type=exec']
        for prop in props: command+=['-p',prop]
        command+=['/usr/bin/python3','-I',str(WORKER),kind,ext]
        done=subprocess.run(command,input=data,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=27,check=False)
        if done.returncode==3: return None,'no_text'
        if done.returncode!=0: return None,'unreadable'
        value=done.stdout.decode('utf-8',errors='strict').strip()
        return (value[:100000],None) if value else (None,'no_text')
    except (OSError, UnicodeError, subprocess.TimeoutExpired): return None,'unreadable'
    finally: SLOTS.release()
