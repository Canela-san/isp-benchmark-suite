"""One window per person (docs/plano/06-aplicativo.md, 6.9): opening the app again brings the open
window to the front instead of starting a second one.

The first instance listens on a loopback port and writes it, with a random token, to a file in
the data folder; the next one reads the file and knocks. Qt's local sockets would do the same, but
Qt's network library is left out of the package (packaging/pyinstaller/trim.py), and a loopback
socket needs nothing more than Python.
"""

from __future__ import annotations

import contextlib
import json
import secrets
import socket
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from ispbench import paths


class InstanceGuard(QObject):
    activate = Signal()

    def __init__(self, path: Path | None = None) -> None:
        super().__init__()
        self.path = path or paths.data_dir() / "app-instance.json"
        self._server: socket.socket | None = None
        self._token = secrets.token_hex(16)

    def another_is_running(self) -> bool:
        """Knock on the open window; ``True`` if it answered (and is now in front)."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            port, token = int(data["port"]), str(data["token"])
        except OSError, ValueError, KeyError, TypeError:
            return False
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5) as knock:
                knock.sendall(token.encode() + b"\n")
                knock.settimeout(0.5)
                return knock.recv(8).startswith(b"ok")
        except OSError:
            return False

    def listen(self) -> None:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(4)
        self._server = server
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps({"port": server.getsockname()[1], "token": self._token}), encoding="utf-8"
        )
        threading.Thread(target=self._serve, name="ispbench-instance", daemon=True).start()

    def _serve(self) -> None:
        server = self._server
        while server is not None:
            try:
                connection, _ = server.accept()
            except OSError:
                return
            with connection:
                connection.settimeout(1.0)
                try:
                    line = connection.recv(64).strip()
                except OSError:
                    continue
                if secrets.compare_digest(line, self._token.encode()):
                    with contextlib.suppress(OSError):
                        connection.sendall(b"ok\n")
                    self.activate.emit()

    def close(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            server.close()
        with contextlib.suppress(OSError, ValueError):
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data.get("token") == self._token:
                self.path.unlink()
