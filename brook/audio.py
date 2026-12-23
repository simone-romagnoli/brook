"""Microphone capture through parec. Ending the process really closes the microphone."""

import os
import select
import shutil
import subprocess
import sys
import threading

RATE = 16000
BLOCK_BYTES = RATE // 10 * 2  # 100 ms, mono s16
STALL_SECONDS = 3
RETRY_SECONDS = 1


class Microphone:
    """Deliver 100 ms blocks to `put` from a thread, restarting parec if it dies or stalls."""

    def __init__(self, put, device="", on_lost=lambda lost: None):
        if not shutil.which("parec"):
            raise SystemExit("parec not found. Install it with: sudo apt install pulseaudio-utils")
        self.command = ["parec", "--raw", "--format=s16le", f"--rate={RATE}", "--channels=1",
                        "--latency-msec=100", *([f"--device={device}"] if device else [])]
        self.put = put
        self.on_lost = on_lost
        self.closed = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        lost = False
        while not self.closed.is_set():
            reason = ""
            try:
                # Its own session, so that Ctrl+C reaches only us and we close it ourselves.
                process = subprocess.Popen(self.command, stdout=subprocess.PIPE, bufsize=0,
                                           start_new_session=True)
                try:
                    for block in self._blocks(process.stdout.fileno()):
                        if lost:
                            print("Microphone is back.", file=sys.stderr, flush=True)
                            lost = False
                            self.on_lost(False)
                        self.put(block)
                finally:
                    process.kill()
                    process.wait()
            except OSError as error:
                reason = f" ({error})"
            if not (self.closed.is_set() or lost):
                print(f"Microphone lost{reason}, retrying...", file=sys.stderr, flush=True)
                lost = True
                self.on_lost(True)
            self.closed.wait(RETRY_SECONDS)

    def _blocks(self, pipe):
        """Yield blocks until parec ends, stops sending audio, or we are closed."""
        buffer, waited = b"", 0.0
        while not self.closed.is_set() and waited < STALL_SECONDS:
            if not select.select([pipe], [], [], 0.2)[0]:
                waited += 0.2
                continue
            data = os.read(pipe, BLOCK_BYTES - len(buffer))
            if not data:
                return
            buffer, waited = buffer + data, 0.0
            if len(buffer) == BLOCK_BYTES:
                yield buffer
                buffer = b""

    def close(self):
        self.closed.set()
        self.thread.join()
