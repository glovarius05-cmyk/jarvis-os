#!/usr/bin/env python3
"""Local stdio MCP for creating office exports from user-provided plain text."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
from urllib.parse import urlencode
from uuid import uuid4

FORMATS = {"pdf": "pdf:writer_pdf_Export", "odt": "odt:writer8",
           "docx": "docx:Office Open XML Text"}
VERSIONS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
TOOL = {
    "name": "write_text_document",
    "description": ("Create a new PDF, DOCX or ODT from final plain text via LibreOffice. "
                    "Use only for explicit document requests. Returns a private Jarvis download link. "
                    "Cannot read or replace existing documents."),
    "inputSchema": {"type":"object", "additionalProperties":False,
        "properties": {"text":{"type":"string","minLength":1,"maxLength":20000},
                       "format":{"type":"string","enum":list(FORMATS)}},
        "required":["text","format"]},
    "annotations":{"readOnlyHint":False, "destructiveHint":False, "openWorldHint":False},
}

class Invalid(ValueError):
    pass

def write_document(args, directory, brain, soffice):
    if not isinstance(args, dict) or set(args) != {"text", "format"}:
        raise Invalid("Expected text and format.")
    body, fmt = args["text"], args["format"]
    if (not isinstance(body, str) or not body.strip() or len(body) > 20000
            or any(ord(c) < 32 and c not in "\n\r\t" or 0xD800 <= ord(c) <= 0xDFFF for c in body)):
        raise Invalid("Supply 1–20,000 characters of plain text.")
    if not isinstance(fmt, str) or fmt not in FORMATS:
        raise Invalid("Choose pdf, odt or docx.")
    name = f"document-{uuid4().hex}.{fmt}"
    with tempfile.TemporaryDirectory(prefix="jarvis-office-") as tmp:
        work = Path(tmp)
        src = work / "document.txt"
        src.write_text(body, encoding="utf-8")
        command = [soffice, "-env:UserInstallation=" + (work/"profile").as_uri(),
                   "--headless", "--nologo", "--nodefault", "--norestore",
                   "--infilter=Text (encoded):UTF8,LF,Liberation Mono,en-US",
                   "--convert-to", FORMATS[fmt], "--outdir", str(work), str(src)]
        env = {"PATH":"/usr/bin:/bin", "HOME":tmp, "TMPDIR":tmp,
               "LANG":"C.UTF-8", "SAL_USE_VCLPLUGIN":"svp"}
        with subprocess.Popen(command, env=env, cwd=tmp, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              start_new_session=True) as proc:
            try:
                code = proc.wait(timeout=22 if os.environ.get("JARVIS_OFFICE_SHARED_EXPORTS") == "1" else 8)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
                raise RuntimeError("LibreOffice conversion timed out.") from None
        result = work / ("document." + fmt)
        if code or not result.is_file() or not (0 < result.stat().st_size <= 2_000_000):
            raise RuntimeError("LibreOffice did not produce a valid-sized document.")
        data = result.read_bytes()
        if not data.startswith(b"%PDF-" if fmt == "pdf" else b"PK\x03\x04"):
            raise RuntimeError("Unexpected LibreOffice output format.")
        dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        staging = "." + name + ".tmp"
        mode = 0o640 if os.environ.get("JARVIS_OFFICE_SHARED_EXPORTS") == "1" else 0o600
        try:
            fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         mode, dir_fd=dfd)
            try:
                with os.fdopen(fd, "wb") as dst:
                    dst.write(data)
                os.link(staging, name, src_dir_fd=dfd, dst_dir_fd=dfd, follow_symlinks=False)
            finally:
                os.unlink(staging, dir_fd=dfd)
        finally:
            os.close(dfd)
    url = "/api/brain/raw?" + urlencode(
        {"path": f"attachments/office-exports/{name}", "brain": brain, "download":"true"})
    return {"filename":name, "format":fmt, "download_url":url}

def dispatch(msg, directory, brain, soffice):
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return {"jsonrpc":"2.0","id":None,"error":{"code":-32600,"message":"Invalid Request"}}
    if "id" not in msg:
        return None
    reply = {"jsonrpc":"2.0","id":msg["id"]}
    method, params = msg.get("method"), msg.get("params") or {}
    if not isinstance(params, dict):
        reply["error"] = {"code":-32602,"message":"Invalid params"}
    elif method == "initialize":
        version = params.get("protocolVersion")
        reply["result"] = {"protocolVersion":version if isinstance(version,str) and version in VERSIONS else "2024-11-05",
                           "capabilities":{"tools":{}}, "serverInfo":{"name":"jarvis-libreoffice","version":"0.1.0"}}
    elif method == "tools/list":
        reply["result"] = {"tools":[TOOL]}
    elif method == "ping":
        reply["result"] = {}
    elif method == "tools/call":
        if params.get("name") != TOOL["name"]:
            reply["error"] = {"code":-32602,"message":"Unknown tool"}
            return reply
        try:
            data = write_document(params.get("arguments"), directory, brain, soffice)
            reply["result"] = {"content":[{"type":"text","text":json.dumps(data)}]}
        except (Invalid, RuntimeError, OSError) as exc:
            msg = str(exc) if isinstance(exc, (Invalid, RuntimeError)) else "Cannot write office export."
            reply["result"] = {"isError":True,"content":[{"type":"text","text":f"ERROR: {msg}"}]}
    else:
        reply["error"] = {"code":-32601,"message":"Method not found"}
    return reply

def main():
    if len(sys.argv) not in (3, 4):
        sys.exit("Usage: libreoffice_mcp.py ABSOLUTE_OFFICE_EXPORTS_DIR BRAIN_NAME [SOFFICE]")
    directory, brain = Path(sys.argv[1]), sys.argv[2]
    soffice = sys.argv[3] if len(sys.argv) == 4 else "/usr/bin/soffice"
    if (not directory.is_absolute() or directory.name != "office-exports" or not directory.is_dir()
            or directory.is_symlink() or not re.fullmatch(r"[\w -]{1,100}", brain)
            or not Path(soffice).is_absolute()):
        sys.exit("Invalid fixed LibreOffice configuration.")
    while line := sys.stdin.buffer.readline(160_001):
        if len(line) > 160_000:
            print('{"jsonrpc":"2.0","id":null,"error":{"code":-32600,"message":"Request too large"}}', flush=True)
            break
        try:
            reply = dispatch(json.loads(line), directory, brain, soffice)
        except (UnicodeDecodeError, ValueError, RecursionError):
            reply = {"jsonrpc":"2.0","id":None,"error":{"code":-32700,"message":"Parse error"}}
        if reply is not None:
            print(json.dumps(reply), flush=True)

if __name__ == "__main__":
    main()
