"""Check the wake phrases: vocabulary, guided recording, misses and false starts."""

import argparse
import json
import shutil

import vosk

from common import BYTES_PER_SECOND, RATE, RECORDINGS, VOSK_MODEL, load_wav, microphone, save_wav

START = "brook start"
STOP = "brook stop"
# Other spellings of the same sounds, scored on the same recordings for comparison.
ALTERNATIVES = [("brooke start", "brooke stop")]
REPEATS = 20
CLIP_SECONDS = 3
SPEECH_SECONDS = 300
BLOCK = BYTES_PER_SECOND // 10  # 100 ms
CONFIRMATIONS = (1, 2, 3, 4, 5)
CLIPS = RECORDINGS / "keywords"


def load_model():
    if not VOSK_MODEL.is_dir():
        raise SystemExit("Vosk model missing. Run: uv run diagnostics/download_models.py")
    vosk.SetLogLevel(-1)
    return vosk.Model(str(VOSK_MODEL))


def missing_words(model, phrases):
    words = {word for phrase in phrases for word in phrase.split()}
    return sorted(word for word in words if model.vosk_model_find_word(word) < 0)


def transcribe(recognizer, audio):
    """Return (text, is_final) as the recognizer shows it after each 100 ms block."""
    texts = []
    for offset in range(0, len(audio), BLOCK):
        if recognizer.AcceptWaveform(audio[offset:offset + BLOCK]):
            texts.append((json.loads(recognizer.Result())["text"], True))
        else:
            texts.append((json.loads(recognizer.PartialResult())["partial"], False))
    return texts


def count(texts, phrase, needed):
    """Count utterances with the phrase in at least `needed` consecutive blocks."""
    detections = streak = 0
    detected = False
    for text, final in texts:
        streak = streak + 1 if f" {phrase} " in f" {text} " else 0
        if streak >= needed and not detected:
            detections += 1
            detected = True
        if final:  # the utterance is over
            streak = 0
            detected = False
    return detections


def score(texts, normal, start, stop, needed):
    """Misses, false detections in normal speech and start/stop confusions."""
    def heard(clips, phrase):
        return sum(count(clip, phrase, needed) > 0 for clip in clips)

    return (len(texts["start"]) - heard(texts["start"], start),
            len(texts["stop"]) - heard(texts["stop"], stop),
            count(normal, start, needed),
            count(normal, stop, needed),
            heard(texts["start"], stop),
            heard(texts["stop"], start))


def vocabulary():
    model = load_model()
    for word in sorted(set(f"{START} {STOP}".split())):
        found = model.vosk_model_find_word(word) >= 0
        print(f"{word!r}: {'in the vocabulary' if found else 'MISSING'}")
    if missing_words(model, [START, STOP]):
        raise SystemExit("Some words are missing: these phrases cannot be recognised.")


def record():
    # The microphone is opened after each Enter, so nothing said before it is kept.
    shutil.rmtree(CLIPS, ignore_errors=True)  # never mix clips from different sessions
    for kind, phrase in (("start", START), ("stop", STOP)):
        input(f"\nSay '{phrase}' {REPEATS} times, once per prompt. Press Enter to begin.")
        with microphone() as read:
            for number in range(1, REPEATS + 1):
                print(f"  [{number}/{REPEATS}] wait", flush=True)
                read(1)  # discarded, so a late answer does not spill into this clip
                print(f"  [{number}/{REPEATS}] say: {phrase}", flush=True)
                save_wav(CLIPS / f"{kind}_{number:02}.wav", read(CLIP_SECONDS))
    input(f"\nNow talk normally for {SPEECH_SECONDS // 60} minutes, in Italian, WITHOUT "
          "saying the two phrases. Press Enter to begin.")
    with microphone() as read:
        parts = []
        for elapsed in range(0, SPEECH_SECONDS, 30):
            print(f"  {SPEECH_SECONDS - elapsed} s left", flush=True)
            parts.append(read(30))
    save_wav(CLIPS / "speech.wav", b"".join(parts))
    print("\nRecording finished.")


def evaluate():
    speech_file = CLIPS / "speech.wav"
    if not speech_file.exists():
        raise SystemExit("No complete recording. Run: uv run diagnostics/keywords.py record")
    model = load_model()
    clips = {kind: [load_wav(p) + bytes(BYTES_PER_SECOND) for p in sorted(CLIPS.glob(f"{kind}_*.wav"))]
             for kind in ("start", "stop")}
    speech = load_wav(speech_file)

    for start, stop in [(START, STOP), *ALTERNATIVES]:
        print(f"\nGrammar: {start!r} / {stop!r}")
        if missing := missing_words(model, [start, stop]):
            print(f"  skipped, not in the vocabulary: {', '.join(missing)}")
            continue
        grammar = json.dumps([start, stop, "[unk]"])

        def run(audio):
            return transcribe(vosk.KaldiRecognizer(model, RATE, grammar), audio)

        print("  decoding, this takes a while...", flush=True)
        texts = {kind: [run(clip) for clip in clips[kind]] for kind in clips}
        normal = run(speech)
        print("  confirm blocks | missed start | missed stop | false starts | false stops"
              " | start heard as stop | stop heard as start")
        starts, stops = len(clips["start"]), len(clips["stop"])
        for needed in CONFIRMATIONS:
            missed_start, missed_stop, false_start, false_stop, as_stop, as_start = score(
                texts, normal, start, stop, needed)
            print(f"  {needed:>14} | {missed_start:>9}/{starts} | {missed_stop:>8}/{stops} | "
                  f"{false_start:>12} | {false_stop:>11} | {as_stop:>16}/{starts} | "
                  f"{as_start:>16}/{stops}", flush=True)


def delete(ask=False):
    if not RECORDINGS.exists():
        print("No recordings to delete.")
    elif ask and input("\nDelete all recordings now? [Y/n] ").strip().lower() == "n":
        print("Kept. Delete them later with: uv run diagnostics/keywords.py delete")
    else:
        shutil.rmtree(RECORDINGS)
        print("Recordings deleted.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["vocabulary", "record", "evaluate", "delete"])
    command = parser.parse_args().command
    if command == "record":
        record()
    elif command == "evaluate":
        evaluate()
        delete(ask=True)
    else:
        {"vocabulary": vocabulary, "delete": delete}[command]()
