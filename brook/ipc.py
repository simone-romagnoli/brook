"""Control socket in $XDG_RUNTIME_DIR, and the single-instance lock.

Only the words start, stop and status go in; only a state description comes out.
"""

import fcntl
import os
import socket
import threading
from pathlib import Path

COMMANDS = ("start", "stop", "status")
TIMEOUT_SECONDS = 2
ALREADY_RUNNING_STATUS = 3  # exit status of a second instance


class AlreadyRunning(Exception):
    pass


def _directory():
    directory = os.environ.get("XDG_RUNTIME_DIR")
    if not directory:
        raise SystemExit("XDG_RUNTIME_DIR is not set: run brook from your desktop session.")
    return Path(directory)


def send(command):
    """Return the reply of the running instance, or None if there is none."""
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(TIMEOUT_SECONDS)
        try:
            client.connect(str(_directory() / "brook.sock"))
            client.sendall(command.encode())
            client.shutdown(socket.SHUT_WR)
            return client.makefile(encoding="utf-8").read() or None
        except (FileNotFoundError, ConnectionRefusedError):
            return None
        except OSError as error:
            raise SystemExit(f"brook is not answering: {error}") from error


class Server:
    """Take the single-instance lock; `serve` then answers commands until `close`."""

    def __init__(self):
        directory = _directory()
        self.path = directory / "brook.sock"
        # The lock, not the socket file, says whether an instance is alive: it goes away
        # with the process, however it ends, so a socket file found here is stale.
        self.lock = open(directory / "brook.lock", "w")  # noqa: SIM115 - held until close
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.lock.close()
            raise AlreadyRunning from None
        self.path.unlink(missing_ok=True)
        self.socket = self.thread = None

    def serve(self, handle):
        """Answer each command with `handle(command)` from a thread."""
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.bind(str(self.path))
        self.path.chmod(0o600)  # before listen: nobody can connect in between
        self.socket.listen()
        self.handle = handle
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        while True:
            try:
                connection, _ = self.socket.accept()
            except OSError:
                return  # closed
            with connection:
                try:
                    connection.settimeout(TIMEOUT_SECONDS)
                    command = connection.recv(16).decode(errors="replace")
                    reply = self.handle(command) if command in COMMANDS else "Unknown command"
                    connection.sendall(reply.encode())
                except OSError:
                    pass  # the client went away

    def close(self):
        if self.thread:
            self.socket.shutdown(socket.SHUT_RDWR)  # wakes up accept
            self.thread.join()
            self.socket.close()
        self.path.unlink(missing_ok=True)
        self.lock.close()
