"""The one place where dictated text leaves the program: a window (xdotool) or the terminal.

The text goes to xdotool on standard input, never on its command line (visible to other
processes). Nothing here may put it in a message either.
"""

import os
import re
import shutil
import subprocess
import sys

from brook.transcribe import sanitize

TIMEOUT_SECONDS = 5  # plus SECONDS_PER_CHARACTER; xdotool itself waits 12 ms per character
SECONDS_PER_CHARACTER = 0.05


def writer(method, terminal=False):
    """Return write(text), which sanitizes and then prints or types. Exit if it cannot.

    write.begin() marks a new dictation; write.enter() presses Enter after it, the only way
    brook ever does. write and write.enter return None, or a description (never the text)
    of what went wrong.
    """
    if not terminal:
        return _window_writer(method)

    def write(text):
        _print(sanitize(text))

    write.begin = lambda: None
    write.enter = lambda: _print("\n")
    return write


def _window_writer(method):
    send = _window_typer(method)
    windows, problems = set(), []  # of the current dictation

    def write(text):
        windows.add(_active_window())
        problem = send(sanitize(text))
        windows.add(_active_window())
        if problem:
            problems.append(problem)
        return problem

    def begin():
        windows.clear()
        problems.clear()

    def enter():
        window = _active_window()
        if problems:
            reason = "some text could not be typed"
        elif window is None or windows - {window}:
            reason = "the focused window changed or is unknown"
        else:
            return _keeping_caps_lock(lambda caps_lock: _run(
                ["key", "--clearmodifiers", "Return"], "the message was not sent"))
        message = f"Enter not pressed: {reason}."
        print(f"\n{message}", file=sys.stderr, flush=True)
        return message

    write.begin, write.enter = begin, enter
    return write


def _active_window():
    try:
        found = subprocess.run(["xdotool", "getactivewindow"], capture_output=True,
                               timeout=TIMEOUT_SECONDS, start_new_session=True, check=True)
    except (subprocess.SubprocessError, OSError):
        return None  # unknown
    return found.stdout.strip() or None


def _print(text):
    sys.stdout.write(text)
    sys.stdout.flush()


def _window_typer(method):
    wayland = os.environ.get("XDG_SESSION_TYPE") == "wayland" or "WAYLAND_DISPLAY" in os.environ
    if method in ("kwin-type", "paste"):
        raise SystemExit(f'[typing] method = "{method}" is not implemented: use "xdotool".')
    if method == "auto" and wayland:
        raise SystemExit("Typing on Wayland is not implemented: log into an X11 session, or "
                         "use --terminal.")
    if not os.environ.get("DISPLAY"):
        raise SystemExit("No X display (DISPLAY is not set): cannot type. Use --terminal.")
    if not shutil.which("xdotool"):
        raise SystemExit("xdotool not found. Install it with: sudo apt install xdotool")
    if not shutil.which("xset"):  # needed to give Caps Lock back after typing
        raise SystemExit("xset not found. Install it with: sudo apt install x11-xserver-utils")
    try:  # any harmless query: it fails if the X server cannot be reached
        subprocess.run(["xdotool", "getmouselocation"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=TIMEOUT_SECONDS, check=True)
    except (subprocess.SubprocessError, OSError) as error:
        raise SystemExit("Cannot reach the X display: check DISPLAY and XAUTHORITY, or use "
                         "--terminal.") from error
    return _xdotool


def _caps_lock_on():
    try:
        state = subprocess.run(["xset", "q"], capture_output=True, text=True,
                               timeout=TIMEOUT_SECONDS, start_new_session=True, check=True)
    except (subprocess.SubprocessError, OSError):
        return None  # unknown
    return re.search(r"Caps Lock:\s+on\b", state.stdout) is not None


def _xdotool(text):
    """Type, in capitals if Caps Lock is on."""
    return _keeping_caps_lock(lambda caps_lock: _type(text.upper() if caps_lock else text))


def _keeping_caps_lock(action):
    """Run action(caps_lock), then turn Caps Lock back on if it turned it off.

    --clearmodifiers switches Caps Lock off, so the capitals are made here, and xdotool
    3.20160805 never switches it on again.
    """
    caps_lock = _caps_lock_on()
    restore_problem = None
    try:
        problem = action(caps_lock)
    finally:  # also after a failure: xdotool may have stopped halfway
        if caps_lock and _caps_lock_on() is False:
            # Keys pressed besides `type`, like Return: fixed here, never from the text.
            restore_problem = _run(["keydown", "Caps_Lock", "keyup", "Caps_Lock"],
                                   "Caps Lock was left off")
    return problem or restore_problem


def _type(text):
    # Line breaks, which `type` would turn into Return, are already spaces.
    return _run(["type", "--clearmodifiers", "--file", "-"], "some words are missing",
         text.encode(), SECONDS_PER_CHARACTER * len(text))


def _run(arguments, consequence, data=None, extra_seconds=0):
    try:
        status = subprocess.run(
            ["xdotool", *arguments], input=data,
            # Without a UTF-8 locale (a bare service) xdotool rejects accented letters.
            env={**os.environ, "LC_ALL": "C.UTF-8"},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,  # Ctrl+C must not kill it with the modifiers released
            timeout=TIMEOUT_SECONDS + extra_seconds, check=False,
        ).returncode
        problem = f"xdotool exit status {status}" if status else ""
    except subprocess.TimeoutExpired:
        problem = "xdotool did not answer in time"
    except OSError as error:
        problem = f"xdotool could not run: {error.strerror}"
    if problem:  # not retried: part of the text may be there already
        message = f"Typing failed ({problem}): {consequence}."
        print(f"\n{message}", file=sys.stderr, flush=True)
        return message
    return None
