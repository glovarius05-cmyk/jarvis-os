"""Local integration check using a real non-root LibreOffice and synthetic documents."""
import importlib.util
import json
import os
from pathlib import Path
import socket
import socketserver
import stat
import subprocess
import sys
import tempfile
from threading import Thread
import zipfile

repo = Path(__file__).resolve().parents[1]
office = repo / "deploy/connectors/libreoffice"
spec = importlib.util.spec_from_file_location("ingest", repo / "backend/app/ingest_office.py")
ingest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ingest)
soffice = os.environ["JARVIS_OFFICE_SOFFICE"]
assert os.getuid() != 0


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        subprocess.run(self.server.argv, stdin=self.request, stdout=self.request,
                       stderr=subprocess.DEVNULL, timeout=27, check=True)


def request(sock, data):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(5)
        conn.connect(str(sock))
        conn.sendall(data)
        conn.shutdown(socket.SHUT_WR)
        return conn.recv(40)


def rpc(request_id, method, params):
    return dict(jsonrpc="2.0", id=request_id, method=method, params=params)


def result(msg):
    result = msg["result"]
    assert not result.get("isError"), result
    return json.loads(result["content"][0]["text"])


def run():
    with tempfile.TemporaryDirectory(prefix="jarvis-office-smoke-") as tmp:
        base = Path(tmp)
        extract_sock = base / "extract.sock"
        export_sock = base / "export.sock"
        exports = base / "office-exports"
        exports.mkdir(mode=0o750)
        with socketserver.UnixStreamServer(str(extract_sock), Handler) as extract, \
                socketserver.UnixStreamServer(str(export_sock), Handler) as export:
            extract.argv = [sys.executable, "-I", str(office / "extract_socket.py")]
            export.argv = [sys.executable, "-I", str(office / "libreoffice_mcp.py"),
                           str(exports), "Brain Default", soffice]
            for server in (extract, export):
                Thread(target=server.serve_forever, daemon=True).start()
            os.environ["JARVIS_OFFICE_EXTRACT_SOCKET"] = str(extract_sock)
            os.environ["JARVIS_OFFICE_SHARED_EXPORTS"] = "1"

            marker = "Jarvis isolated document 6712"
            messages = [rpc(1, "initialize", {"protocolVersion":"2025-06-18"}), rpc(2, "tools/list", {})]
            for number, fmt in enumerate(("docx", "pdf", "odt"), start=3):
                messages.append(rpc(number, "tools/call", {"name":"write_text_document",
                                                           "arguments":{"format":fmt,"text":marker}}))
            messages.append(rpc(6, "tools/call", {"name":"write_text_document",
                                                  "arguments":{"format":"../bad","text":marker}}))
            blob = "".join(json.dumps(msg) + "\n" for msg in messages).encode()
            bridge = [sys.executable, "-I", str(office / "mcp_socket_bridge.py"), str(export_sock)]
            with subprocess.Popen(bridge, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
                proc.stdin.write((json.dumps(messages[0]) + "\n").encode())
                proc.stdin.flush()
                # Must answer while stdin remains open: MCP is long-lived request/response.
                first = json.loads(proc.stdout.readline())
                assert first["id"] == 1
                rest = b"\n".join(blob.splitlines()[1:]) + b"\n"
                output, _ = proc.communicate(rest, timeout=28)
                assert proc.returncode == 0
            replies = {item["id"]:item for item in [json.loads(line) for line in output.splitlines()]}
            assert replies[2]["result"]["tools"][0]["name"] == "write_text_document"
            assert replies[6]["result"]["isError"]
            for number, fmt in enumerate(("docx", "pdf", "odt"), start=3):
                meta = result(replies[number])
                file = exports / meta["filename"]
                assert file.suffix == "." + fmt
                assert stat.S_IMODE(file.stat().st_mode) == 0o640
                assert file.stat().st_uid == os.getuid()
                assert zipfile.is_zipfile(file) if fmt != "pdf" else file.read_bytes().startswith(b"%PDF-")
                kind = "pdf" if fmt == "pdf" else "fodt"
                text, error = ingest.read_upload(kind, "." + fmt, file.read_bytes())
                assert error is None and marker in text, (fmt, error, text)
                print("PASS", fmt, "export, group-readable mode, re-import")
            assert ingest.office_available()
            assert request(extract_sock, b'{"kind":"pdf","ext":"../"}\n') == b"2"
            assert request(extract_sock, b"z"*129+b"\n") == b"2"
            os.environ["JARVIS_OFFICE_EXTRACT_SOCKET"] = str(base / "missing.sock")
            assert not ingest.office_available()
            assert ingest.read_upload("plain", ".txt", b"test") == (None, "unreadable")
            os.environ.pop("JARVIS_OFFICE_EXTRACT_SOCKET")
            assert not ingest.office_available()
            assert ingest.read_upload("plain", ".txt", b"test") == (None, "unreadable")
            print("PASS MCP remains interactive; invalid requests and missing socket fail closed")
            print("PASS non-root uid", os.getuid())
            for server in (extract, export):
                server.shutdown()



def run_pipes():
    """Exercise real conversions on hosts whose sandbox forbids AF_UNIX."""
    with tempfile.TemporaryDirectory(prefix="jarvis-office-pipe-") as tmp:
        exports = Path(tmp) / "office-exports"
        exports.mkdir(mode=0o750)
        os.environ["JARVIS_OFFICE_SHARED_EXPORTS"] = "1"
        marker = "Jarvis isolated document 6712"
        for number, fmt in enumerate(("docx", "pdf", "odt"), start=1):
            message = rpc(number, "tools/call", {"name": "write_text_document",
                           "arguments": {"text": marker, "format": fmt}})
            worker = [sys.executable, "-I", str(office / "libreoffice_mcp.py"),
                      str(exports), "Brain Default", soffice]
            output = subprocess.run(worker, input=(json.dumps(message) + "\n").encode(),
                                    stdout=subprocess.PIPE, check=True, timeout=15).stdout
            meta = result(json.loads(output))
            file = exports / meta["filename"]
            assert file.stat().st_uid == os.getuid()
            assert stat.S_IMODE(file.stat().st_mode) == 0o640
            assert zipfile.is_zipfile(file) if fmt != "pdf" else file.read_bytes().startswith(b"%PDF-")
            kind = "pdf" if fmt == "pdf" else "fodt"
            header = json.dumps({"kind": kind, "ext": "." + fmt}).encode() + b"\n"
            reader = [sys.executable, "-I", str(office / "extract_socket.py")]
            reply = subprocess.run(reader, input=header + file.read_bytes(), stdout=subprocess.PIPE,
                                   check=True, timeout=27).stdout
            assert reply.startswith(b"0") and marker.encode() in reply, (fmt, reply)
            print("PASS", fmt, "export and import, mode 0640, non-root UID", os.getuid())
        for invalid in (b"z" * 129 + b"\n", b'{"kind":"pdf","ext":"../"}\n',
                        b'{"kind":[],"ext":".pdf"}\n'):
            reply = subprocess.run(reader, input=invalid, stdout=subprocess.PIPE,
                                   check=True, timeout=5).stdout
            assert reply == b"2"
        print("PASS malformed headers; socket, systemd and multi-user isolation not exercised")


if __name__ == "__main__":
    run_pipes() if sys.argv[1:] == ["--pipes"] else run()
