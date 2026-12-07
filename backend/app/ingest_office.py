import subprocess
from pathlib import Path
from threading import BoundedSemaphore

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

def office_available():
    return WORKER.is_file() and Path("/usr/bin/systemd-run").is_file()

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
