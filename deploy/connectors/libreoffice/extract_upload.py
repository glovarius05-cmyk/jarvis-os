import os, subprocess, sys, tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

CAP=100000
TEXT='{urn:oasis:names:tc:opendocument:xmlns:text:1.0}'
TAB='{urn:oasis:names:tc:opendocument:xmlns:table:1.0}'
PARAS={TEXT+'p',TEXT+'h'}

def paragraph(p):
    buf=[p.text or '']
    for c in p:
        if c.tag==TEXT+'s':
            try: n=max(1,min(1000,int(c.get(TEXT+'c','1'))))
            except ValueError: n=1
            buf.append(' '*n)
        elif c.tag==TEXT+'tab': buf.append(chr(9))
        elif c.tag==TEXT+'line-break': buf.append(chr(10))
        else: buf.append(paragraph(c))
        buf.append(c.tail or '')
    return ''.join(buf)

def lines(root, kind):
    if kind!='fods':
        for p in root.iter():
            if p.tag in PARAS: yield paragraph(p)
        return
    for sheet in root.iter(TAB+'table'):
        yield '['+(sheet.get(TAB+'name') or 'Sheet')+']'
        for row in sheet.iter(TAB+'table-row'):
            cells=[]
            for c in row:
                if c.tag not in {TAB+'table-cell',TAB+'covered-table-cell'}: continue
                value=' '.join(paragraph(p) for p in c if p.tag in PARAS)
                try: n=max(1,min(256,int(c.get(TAB+'number-columns-repeated','1'))))
                except ValueError: n=1
                cells.extend([value]*min(n,256-len(cells)))
                if len(cells)>=256: break
            if any(cells): yield chr(9).join(cells).rstrip(chr(9))

def main():
    kind,ext=sys.argv[1:3]
    if kind not in {'fodt','fods','fodp','fodg','plain','pdf'} or not ext.startswith('.') or not ext[1:].isalnum() or len(ext)>12: return 2
    cap=50*1024*1024
    data=sys.stdin.buffer.read(cap+1)
    if len(data)>cap: return 2
    with tempfile.TemporaryDirectory(prefix='jarvis-office-read-') as tmp:
        d=Path(tmp); src=d/('source'+ext)
        if kind=='plain':
            encoding='utf-16' if data.startswith((bytes([255,254]),bytes([254,255]))) else 'utf-8-sig'
            try: value=data.decode(encoding)
            except UnicodeDecodeError: value=data.decode('cp1251',errors='replace')
            if chr(0) in value: return 2
            src=d/'source.txt'; data=value.encode()
        src.write_bytes(data)
        profile=d/'profile'; (profile/'user').mkdir(parents=True)
        (profile/'user'/'registrymodifications.xcu').write_text('''<?xml version="1.0" encoding="UTF-8"?><oor:items xmlns:oor="http://openoffice.org/2001/registry"><item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item></oor:items>''')
        env={'PATH':'/usr/bin:/bin','HOME':tmp,'TMPDIR':tmp,'LANG':'C.UTF-8','SAL_USE_VCLPLUGIN':'svp'}
        target='fodg' if kind=='pdf' else ('fodt' if kind=='plain' else kind)
        soffice=os.environ.get('JARVIS_OFFICE_SOFFICE','/usr/bin/soffice')
        if not Path(soffice).is_absolute(): return 2
        args=[soffice,'-env:UserInstallation='+profile.as_uri(),'--headless','--nologo','--nodefault','--norestore','--nolockcheck']
        if kind=='plain': args+=['--infilter=Text (encoded):UTF8']
        if kind=='pdf': args+=['--infilter=draw_pdf_import']
        out=d/'output'; out.mkdir()
        filters={'fodt':'OpenDocument Text Flat XML','fods':'OpenDocument Spreadsheet Flat XML','fodp':'OpenDocument Presentation Flat XML','fodg':'OpenDocument Drawing Flat XML'}
        args+=['--convert-to',target+':'+filters[target],'--outdir',str(out),str(src)]
        try:
            subprocess.run(args,cwd=tmp,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL,timeout=15,check=True)
        except subprocess.SubprocessError:
            if kind!='pdf':
                raise
            # LibreOffice Draw may be unavailable; retain the existing text-layer
            # fallback rather than rejecting a valid PDF before reaching it.
        converted=out/('source.'+target); text=''
        if converted.is_file() and converted.stat().st_size<24*1024*1024:
            try:
                root=ET.parse(converted).getroot(); chunks=[]; total=0
                for line in lines(root,target):
                    if not line.strip(): continue
                    chunks.append(line[:CAP-total]); total+=len(chunks[-1])+1
                    if total>=CAP: break
                text=chr(10).join(chunks).strip()
            except (ValueError,ET.ParseError,RecursionError): pass
        if not text and kind=='pdf':
            fallback=d/'pdf-text.txt'
            subprocess.run(['/usr/bin/pdftotext','-enc','UTF-8',str(src),str(fallback)],cwd=tmp,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5)
            if fallback.is_file():
                with fallback.open(encoding='utf-8',errors='replace') as f: text=f.read(CAP).strip()
        if not text: return 3
        sys.stdout.buffer.write(text[:CAP].encode()); return 0

if __name__=='__main__':
    try: sys.exit(main())
    except (subprocess.SubprocessError,OSError,ValueError,RecursionError): sys.exit(2)
