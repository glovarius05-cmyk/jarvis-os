"""One socket-activated LibreOffice extraction, with a bounded request and response."""
import json
import re
import subprocess
import sys
from pathlib import Path

KINDS = {"fodt", "fods", "fodp", "fodg", "plain", "pdf"}
MAX_INPUT = 50 * 1024 * 1024
MAX_OUTPUT = 400000
WORKER = Path(__file__).resolve().with_name("extract_upload.py")


def main():
    inp, out = sys.stdin.buffer, sys.stdout.buffer
    try:
        header = inp.readline(129)
        if len(header) > 128 or not header.endswith(b"\n"):
            raise ValueError
        args = json.loads(header)
        if not isinstance(args, dict) or set(args) != {"kind", "ext"}:
            raise ValueError
        kind, ext = args["kind"], args["ext"]
        if (not isinstance(kind, str) or kind not in KINDS or not isinstance(ext, str)
                or not re.fullmatch(r"\.[a-zA-Z0-9]{1,11}", ext)):
            raise ValueError
        data = inp.read(MAX_INPUT + 1)
        if len(data) > MAX_INPUT:
            raise ValueError
        done = subprocess.run([sys.executable, "-I", str(WORKER), kind, ext],
                              input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              check=False, timeout=22)
        if done.returncode == 0 and len(done.stdout) <= MAX_OUTPUT and done.stdout:
            reply = b"0" + done.stdout
        elif done.returncode == 3:
            reply = b"3"
        else:
            reply = b"2"
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
        reply = b"2"
    out.write(reply)
    out.flush()


if __name__ == "__main__":
    main()
