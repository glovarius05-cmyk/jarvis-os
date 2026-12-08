"""Bridge stdio MCP to the local, socket-activated export service without sudo."""
import os
import socket
import sys
from threading import Thread


def main():
    if len(sys.argv) != 2 or not os.path.isabs(sys.argv[1]):
        return 2
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(5)
            conn.connect(sys.argv[1])
            conn.settimeout(None)

            def forward_input():
                try:
                    while chunk := os.read(0, 65536):
                        conn.sendall(chunk)
                    conn.shutdown(socket.SHUT_WR)
                except OSError:
                    pass

            Thread(target=forward_input, daemon=True).start()
            while chunk := conn.recv(65536):
                view = memoryview(chunk)
                while view:
                    view = view[os.write(1, view):]
    except OSError:
        print("LibreOffice socket is unavailable.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
