"""Offline voice dictation. Without arguments: the application (top bar and tray icon).

start: turn listening on, launching the application if it is not running. stop: turn
listening off (microphone closed); the application stays. status: print the state.
test: check the microphone, the models and the typing tool, without typing anything.
"""

import argparse
import resource
import signal
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np

from brook import config, ipc, typist
from brook.audio import BLOCK_BYTES, RATE, Microphone
from brook.controller import (
    NEMOTRON,
    VOSK_MODEL,
    Background,
    Controller,
    check_models,
    keyword_recognizers,
    speech_model,
)
from brook.engine import Engine
from brook.transcribe import Transcriber

__all__ = ["NEMOTRON", "VOSK_MODEL", "Background", "keyword_recognizers", "speech_model"]
LAUNCH_SECONDS = 10
SERVICE = Path.home() / ".config/systemd/user/brook.service"  # from install.sh


def status(state):
    print(f"\n[{state.value}]", file=sys.stderr, flush=True)


def read_wav(path):
    try:
        with wave.open(path, "rb") as source:
            if (source.getframerate(), source.getnchannels(), source.getsampwidth()) != \
                    (RATE, 1, 2):
                raise SystemExit(f"{path}: expected a 16 kHz mono 16-bit WAV file.")
            return source.readframes(source.getnframes())
    except (OSError, EOFError, wave.Error) as error:
        raise SystemExit(f"{path}: {error}") from error


def interrupt(*_):
    raise KeyboardInterrupt


def load_settings():
    try:
        return config.load()
    except (config.ConfigError, OSError) as error:
        raise SystemExit(str(error)) from error


def transcribe_wav(settings, path):
    write = typist.writer(settings["typing"]["method"], terminal=True)
    check_models()
    start, stop, send = (settings["keywords"][k] for k in ("start", "stop", "send"))
    transcriber = Transcriber(speech_model(settings["transcription"]["threads"]), write, start,
                              stop, send, settings["transcription"]["language"], write.begin,
                              write.enter)
    data = read_wav(path) + bytes(3 * RATE * 2)
    engine = Engine(start, stop, send, keyword_recognizers(start, stop, send), transcriber, status)
    began = time.perf_counter()
    for offset in range(0, len(data), BLOCK_BYTES):
        engine.feed(data[offset:offset + BLOCK_BYTES])
    engine.end_of_input()
    print(f"\nreal-time factor {(time.perf_counter() - began) / (len(data) / 2 / RATE):.2f}"
          f" | peak RAM {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.0f} MB",
          file=sys.stderr)


def dictate_to_terminal(settings):
    printed = None

    def changed():
        nonlocal printed
        if controller.state not in (None, printed):
            printed = controller.state
            status(printed)

    controller = Controller(settings, terminal=True, on_change=changed)
    print("Loading the speech model...", file=sys.stderr, flush=True)
    began = time.perf_counter()
    controller.load()
    print(f"Loaded in {time.perf_counter() - began:.1f} s.", file=sys.stderr)
    signal.signal(signal.SIGTERM, interrupt)
    print(f"Say '{settings['keywords']['start']}' to dictate, "
          f"'{settings['keywords']['stop']}' to finish, "
          f"'{settings['keywords']['send']}' to finish and press Enter. Ctrl+C to quit.",
          file=sys.stderr)
    try:
        controller.run()
    except KeyboardInterrupt:
        pass


def command(name):
    """start, stop or status, sent to the running application."""
    answer = ipc.send(name)
    if answer is None and name == "start":
        answer = launch()
    if answer is None:
        print("brook is not running.")
        return 1
    print(answer)
    return 1 if answer.startswith("Error:") else 0


def start_service():
    """Start the installed systemd service; False if that is not possible."""
    if not SERVICE.is_file():
        return False
    try:
        for action in ("reset-failed", "start"):  # reset: it may have given up restarting
            done = subprocess.run(["systemctl", "--user", action, SERVICE.name],
                                  capture_output=True, timeout=LAUNCH_SECONDS, check=False)
    except (subprocess.SubprocessError, OSError):
        return False
    return done.returncode == 0


def launch():
    """Start the application (as the service, if installed) and switch listening on."""
    application = None
    if not start_service():
        application = subprocess.Popen(
            [sys.executable, "-P", "-m", "brook"], stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    deadline = time.monotonic() + LAUNCH_SECONDS
    # Another instance starting at the same time holds the lock before it answers.
    while (time.monotonic() < deadline
           and (application is None
                or application.poll() in (None, ipc.ALREADY_RUNNING_STATUS))):
        if (answer := ipc.send("start")) is not None:
            return answer
        time.sleep(0.1)
    if (answer := ipc.send("start")) is not None:
        return answer
    raise SystemExit("brook did not start. Run `brook` in a terminal to see why.")


def check_microphone(settings):
    """Listen for one second; nothing is kept."""
    blocks, enough = [], threading.Event()

    def put(block):
        blocks.append(block)
        if len(blocks) >= 10:
            enough.set()

    microphone = Microphone(put, settings["audio"]["device"])
    enough.wait(4)
    microphone.close()
    if not blocks:
        raise SystemExit("no audio from parec: check the microphone and [audio] device")
    if not np.abs(np.frombuffer(b"".join(blocks), np.int16)).max():
        raise SystemExit("only silence: is the microphone muted?")


def diagnose():
    """Return 0 if every check passes."""
    settings = load_settings()

    def models():
        check_models()
        keyword_recognizers(*(settings["keywords"][k] for k in ("start", "stop", "send")))
        speech_model(settings["transcription"]["threads"])

    failures = 0
    for name, check in (
            ("microphone", lambda: check_microphone(settings)),
            ("models", models),
            # Checks the tool and the display only: typing would land in your window.
            ("typing", lambda: typist.writer(settings["typing"]["method"]))):
        try:
            check()
            print(f"{name}: OK", flush=True)
        except (Exception, SystemExit) as error:  # noqa: BLE001 - reported
            failures += 1
            print(f"{name}: FAILED - {error}", flush=True)
    return 1 if failures else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", choices=["start", "stop", "status", "test"])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--terminal", action="store_true",
                      help="no bar: dictate and print the text here instead of typing it")
    mode.add_argument("--wav", help="print the text of a 16 kHz mono 16-bit WAV file")
    args = parser.parse_args()
    if args.command and (args.terminal or args.wav):
        parser.error("--terminal and --wav do not go with a command")
    if args.command == "test":
        return diagnose()
    if args.command:
        return command(args.command)
    if args.wav:
        return transcribe_wav(load_settings(), args.wav)
    if args.terminal:
        return dictate_to_terminal(load_settings())
    from brook import ui  # Qt only when there is something to show
    return ui.run()


if __name__ == "__main__":
    sys.exit(main())
