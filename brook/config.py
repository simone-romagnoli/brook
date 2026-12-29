"""Load ~/.config/brook/config.toml, creating it with the defaults if missing."""

import re
import tomllib
from pathlib import Path

PATH = Path.home() / ".config/brook/config.toml"

DEFAULT = """\
[keywords]
start = "brook start"
stop = "brook stop"
send = "brook send"            # stop, then press Enter

[transcription]
language = "it"
threads = 4

[audio]
device = ""              # empty = default microphone

[typing]
method = "auto"          # auto, xdotool, kwin-type, paste

[ui]
show_bar = true
on_at_startup = true
"""


def _phrase(value):
    return isinstance(value, str) and re.fullmatch(r"[^\W\d_]+( [^\W\d_]+)*", value) is not None \
        and value == value.lower()


def _boolean(value):
    return isinstance(value, bool)


# (section, key): (check, what was expected)
RULES = {
    ("keywords", "start"): (_phrase, "lowercase words separated by single spaces"),
    ("keywords", "stop"): (_phrase, "lowercase words separated by single spaces"),
    ("keywords", "send"): (_phrase, "lowercase words separated by single spaces"),
    ("transcription", "language"): (lambda v: v in ("it", "en", "auto"), '"it", "en" or "auto"'),
    ("transcription", "threads"): (lambda v: type(v) is int and v > 0, "a whole number above 0"),
    ("audio", "device"): (lambda v: isinstance(v, str), "a device name in quotes"),
    ("typing", "method"): (lambda v: v in ("auto", "xdotool", "kwin-type", "paste"),
                           '"auto", "xdotool", "kwin-type" or "paste"'),
    ("ui", "show_bar"): (_boolean, "true or false"),
    ("ui", "on_at_startup"): (_boolean, "true or false"),
}


class ConfigError(Exception):
    pass


def _parts(name):
    return [part.strip().strip("\"'") for part in name.split(".")]


def _line(text, section, key):
    """Describe the line that sets section.key, for error messages."""
    wanted = [section] if key is None else [section, key]
    table = []
    for number, line in enumerate(text.splitlines(), 1):
        if header := re.match(r"\s*\[\[?([^\]]*)\]", line):
            table = path = _parts(header[1])
        elif assignment := re.match(r"\s*([^=#]+?)\s*=\s*(\{?)", line):
            path = table + _parts(assignment[1])
            if assignment[2] and path == wanted[:len(path)]:  # inline table
                path = wanted
        else:
            continue
        if path[:len(wanted)] == wanted:
            return f"line {number} ({line.strip()})"
    return ".".join(wanted)


def load(path=PATH):
    """Return {section: {key: value}}; missing values take their defaults."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(DEFAULT, encoding="utf-8")
    config = tomllib.loads(DEFAULT)
    try:
        text = path.read_text(encoding="utf-8")
        user = tomllib.loads(text + "\n")  # so errors on the last line name it
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"{path}: {error}") from error

    sections = ", ".join(config)
    for section, values in user.items():
        if section not in config:
            raise ConfigError(f"{path}: {_line(text, section, None)}: unknown section, "
                              f"expected one of: {sections}")
        if not isinstance(values, dict):
            raise ConfigError(f"{path}: {_line(text, section, None)}: expected a "
                              f"[{section}] section")
        for key, value in values.items():
            if key not in config[section]:
                raise ConfigError(f"{path}: {_line(text, section, key)}: unknown key, expected "
                                  f"one of: {', '.join(config[section])}")
            check, expected = RULES[section, key]
            if not check(value):
                raise ConfigError(f"{path}: {_line(text, section, key)}: expected {expected}")
            config[section][key] = value
    phrases = config["keywords"]
    for key, others, named in (("stop", ("start",), "start phrase"),
                               ("send", ("start", "stop"), "start and stop phrases")):
        if phrases[key] in [phrases[other] for other in others]:
            raise ConfigError(f"{path}: {_line(text, 'keywords', key)}: expected a phrase "
                              f"different from the {named}")
    return config
