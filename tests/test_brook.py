"""No microphone needed: uv run python -m unittest discover -s tests

Most tests use fake recognizers. The last class runs the real models on synthetic speech
(ffmpeg's flite voices) and is skipped when either is missing.
"""

import json
import queue
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from brook import __main__ as app
from brook import config
from brook.audio import Microphone
from brook.engine import Engine, State
from brook.transcribe import Transcriber, sanitize

BLOCK = bytes(3200)  # 100 ms of silence


def silence(seconds):
    return bytes(int(seconds * 16000) * 2)


class FakeSpeech:
    """Stands for the sherpa recognizer: a token appears once the audio reaches its time."""

    def __init__(self, *script):
        self.script = script  # (token, time)

    def create_stream(self):
        self.seconds = 0.0
        return SimpleNamespace(set_option=lambda *a: None, input_finished=lambda: None,
                               accept_waveform=self._accept)

    def _accept(self, rate, samples):
        self.seconds += len(samples) / rate

    def is_ready(self, stream):
        return False

    def decode_stream(self, stream):
        pass

    def get_result_all(self, stream):
        heard = [(token, at) for token, at in self.script if at <= self.seconds + 1e-6]
        return SimpleNamespace(tokens=[t for t, _ in heard], timestamps=[a for _, a in heard])


def transcriber(*script):
    output = []
    engine = Transcriber(FakeSpeech(*script), output.append, "brook start", "brook stop", "it")
    return engine, output


def run(script, cut, seconds=6.0):
    """One dictation of `seconds`, then stop at `cut`; return the text written."""
    speech, output = transcriber(*script)
    speech.start()
    for _ in range(int(seconds * 10)):
        speech.audio(BLOCK, None)
    speech.stop(cut)
    return "".join(output)


class TranscriberTest(unittest.TestCase):
    def test_no_control_characters(self):
        self.assertEqual(sanitize("a\nb\r\tc\x00d\x1b\u2028e\u2029\x85"), "a b  c d  e  ")
        text = run([(" ciao\n", .5), (" a\r\nb", 1), ("\t", 1.1), (" c\x0b\u2028d\n", 5.9)], None)
        self.assertEqual(text.split(), ["ciao", "a", "b", "c", "d"])
        self.assertTrue(all(c.isprintable() for c in text), repr(text))

    def written_after(self, script, *seconds, hold_from=None):
        """The text written so far at each of the given times of one dictation."""
        speech, output = transcriber(*script)
        speech.start()
        fed, seen = 0, []
        for until in seconds:
            for _ in range(round(until * 10) - fed):
                speech.audio(BLOCK, hold_from)
            fed = round(until * 10)
            seen.append("".join(output))
        return seen

    def test_words_are_held_back(self):
        script = [(" uno", .5), (" due", 1.0), (" tre", 1.5)]
        # "uno" has two words after it: only the time hold applies, 0.5 + 1.6.
        self.assertEqual(self.written_after(script, 2.0, 2.1), ["", "uno"])

    def test_last_two_words_wait_for_a_pause(self):
        script = [(" uno", .5), (" due", 1.0)]
        self.assertEqual(self.written_after(script, 3.4, 3.5), ["", "uno due"])

    def test_words_are_not_split(self):
        script = [(" per", .5), ("ché", 1.0)]
        self.assertEqual(self.written_after(script, 3.4, 3.5), ["", "perché"])

    def test_possible_stop_phrase_freezes_the_text(self):
        script = [(" uno", .5), (" bruk", 2.4)]
        self.assertEqual(self.written_after(script, 6, hold_from=2.0), ["uno"])

    def test_nothing_from_the_stop_phrase_on(self):
        script = [(" Scrivi", .4), (" ciao", 1.0), (".", 1.2), (" Bru", 2.4), (" stop", 2.8),
                  (" dopo", 3.5)]
        self.assertEqual(run(script, cut=2.0, seconds=3.6), "Scrivi ciao.")

    def test_keywords_are_removed_at_the_edges_only(self):
        script = [(" Brook", .1), (" start,", .3), (" the", .6), (" brook", .9),
                  (" stopped", 1.2), (" Brook", 1.5), (" stop.", 1.8)]
        # Short dictations: everything is still held when the final flush strips the edges.
        self.assertEqual(run(script, cut=None, seconds=1.8), "the brook stopped")
        self.assertEqual(run([(" ciao", .5), (" brook", 1.0)], cut=None, seconds=1.2), "ciao")

    def test_space_between_dictations_and_discard(self):
        speech, output = transcriber((" uno", .2))
        for _ in range(2):
            speech.start()
            speech.audio(silence(.5), None)
            speech.stop(None)
        speech.start()
        speech.audio(silence(.5), None)
        speech.discard()
        speech.stop(None)
        self.assertEqual("".join(output), "uno uno")


def word(text, start, end, conf=1.0):
    return {"word": text, "start": start, "end": end, "conf": conf}


def phrase(second, start, conf=1.0):
    return [word("brook", start, start + .3, conf), word(second, start + .3, start + .7, conf)]


class FakeVosk:
    """One step per block, shared by all the recognizers the engine creates."""

    def __init__(self):
        self.steps = []
        self.final_words = []

    def partial(self, text="", words=(), times=1):
        self.steps += [("partial", text, list(words))] * times

    def final(self, words):
        self.steps.append(("final", "", words))

    def AcceptWaveform(self, block):
        self.step = self.steps.pop(0) if self.steps else ("partial", "", [])
        return self.step[0] == "final"

    def PartialResult(self):
        return json.dumps({"partial": self.step[1], "partial_result": self.step[2]})

    def Result(self):
        return json.dumps({"text": " ".join(w["word"] for w in self.step[2]),
                           "result": self.step[2]})

    def FinalResult(self):
        return json.dumps({"result": self.final_words})


class Recorder:
    def __init__(self):
        self.calls, self.done = [], None

    def start(self):
        self.calls.append(("start",))

    def audio(self, block, candidate):
        self.calls.append(("audio", len(block) // 2, candidate))

    def stop(self, cut, done):
        self.calls.append(("stop", cut))
        self.done = done

    def discard(self):
        self.calls.append(("discard",))


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.vosk, self.out = FakeVosk(), Recorder()
        self.engine = Engine("brook start", "brook stop", lambda: self.vosk, self.out)

    def feed(self, blocks):
        for _ in range(blocks):
            self.engine.feed(BLOCK)

    def dictate(self):
        self.vosk.final_words = phrase("start", .2)  # ends at 0.9 s
        self.vosk.partial("brook start", times=5)
        self.feed(5)

    def test_start_needs_five_confirmations_and_confidence(self):
        self.vosk.final_words = phrase("start", 0)
        self.vosk.partial("brook start", times=4)
        self.vosk.partial("brook")
        self.feed(5)
        self.vosk.final(phrase("start", 0))  # natural final, not confirmed enough
        self.feed(1)
        self.vosk.final_words = phrase("start", 0, conf=.89)
        self.vosk.partial("brook start", times=5)
        self.feed(5)
        self.assertEqual(self.engine.state, State.IDLE)
        self.assertEqual(self.out.calls, [])

    def test_dictation_starts_at_the_end_of_the_start_phrase(self):
        self.vosk.partial(times=10)
        self.feed(10)
        # The recognizer is fresh since sample 0, so the phrase ends at 0.9 s of 1.5 s.
        self.dictate()
        self.assertEqual(self.engine.state, State.DICTATING)
        self.assertEqual(self.out.calls, [("start",), ("audio", 9600, None)])

    def test_stop_cuts_at_the_start_of_the_stop_phrase(self):
        self.dictate()  # dictation starts at 0.5 s: the phrase end is past the audio so far
        self.out.calls.clear()
        self.vosk.final(phrase("start", 0))  # start phrase means nothing while dictating
        self.feed(1)  # 0.6 s, new recognizer
        self.vosk.partial("[unk] brook", times=2)
        self.vosk.partial("[unk] brook stop [unk]")
        self.vosk.partial("[unk] brook [unk]")
        self.feed(4)
        held = [call[2] for call in self.out.calls[-4:]]
        self.assertEqual(len(set(held[:3])), 1)  # frozen where it first showed up, at 0.7 s
        self.assertAlmostEqual(held[0], .7 - .9 - .6)
        self.assertIsNone(held[3])
        self.vosk.final(phrase("stop", .5, conf=.5))  # rejected: dictation goes on
        self.feed(1)
        self.assertEqual(self.engine.state, State.DICTATING)
        self.vosk.final(phrase("stop", .4))  # recognizer fresh since the rejected one, at 1.1 s
        self.feed(1)
        self.assertEqual(self.engine.state, State.FINALIZING)
        self.assertEqual(self.out.calls[-1][0], "stop")
        self.assertAlmostEqual(self.out.calls[-1][1], 1.1 + .4 - .9)
        calls = len(self.out.calls)
        self.feed(3)
        self.assertEqual(len(self.out.calls), calls)  # no audio after the stop phrase
        self.out.done()
        self.assertEqual(self.engine.state, State.IDLE)

    def test_switch_off_discards_and_ignores_audio(self):
        self.dictate()
        self.engine.switch_off()
        self.assertEqual(self.out.calls[-1], ("discard",))
        self.dictate()
        self.assertEqual(self.engine.state, State.OFF)
        self.assertEqual(self.out.calls[-1], ("discard",))
        self.engine.switch_on()
        self.assertEqual(self.engine.state, State.IDLE)


class MicrophoneTest(unittest.TestCase):
    def test_restarts_when_the_recorder_dies(self):
        popen = subprocess.Popen

        def one_block_then_exit(command, **options):
            return popen(["head", "-c", "3200", "/dev/zero"], **options)

        blocks = queue.Queue()
        with mock.patch("shutil.which", return_value="parec"), \
                mock.patch("subprocess.Popen", one_block_then_exit), \
                mock.patch("brook.audio.RETRY_SECONDS", .01), mock.patch("sys.stderr"):
            microphone = Microphone(blocks.put)
            try:
                for _ in range(3):  # one block per run of the fake recorder
                    self.assertEqual(blocks.get(timeout=5), BLOCK)
            finally:
                microphone.close()


    def test_survives_a_recorder_that_cannot_start(self):
        popen = subprocess.Popen
        attempts = []

        def fail_once(command, **options):
            attempts.append(command)
            if len(attempts) == 1:
                raise OSError("no more processes")
            return popen(["head", "-c", "3200", "/dev/zero"], **options)

        blocks = queue.Queue()
        with mock.patch("shutil.which", return_value="parec"), \
                mock.patch("subprocess.Popen", fail_once), \
                mock.patch("brook.audio.RETRY_SECONDS", .01), mock.patch("sys.stderr"):
            microphone = Microphone(blocks.put)
            try:
                self.assertEqual(blocks.get(timeout=5), BLOCK)
            finally:
                microphone.close()


class SlowTranscriber:
    """A call to `audio` writes, waits to be released, then writes again."""

    def __init__(self, write):
        self.write, self.calls = write, []
        self.entered, self.release, self.idle = (threading.Event() for _ in range(3))

    def start(self):
        self.calls.append("start")

    def audio(self, block, hold_from):
        self.write("before")
        self.entered.set()
        self.release.wait(5)
        self.write("after")

    def stop(self, cut, done):
        self.calls.append("stop")
        done()

    def discard(self):
        self.calls.append("discard")
        self.idle.set()


class BackgroundTest(unittest.TestCase):
    def test_discard_drops_queued_calls_and_later_writes(self):
        output = []
        slow = SlowTranscriber(output.append)
        worker = app.Background(slow, lambda done: None)
        worker.audio(BLOCK, None)
        self.assertTrue(slow.entered.wait(5))
        worker.stop(None, lambda: None)
        worker.discard()
        slow.release.set()
        self.assertTrue(slow.idle.wait(5))
        self.assertEqual(output, ["before"])
        self.assertEqual(slow.calls, ["discard"])

    def test_completion_is_posted_not_run_on_the_worker(self):
        posted = queue.Queue()
        worker = app.Background(SlowTranscriber(None), posted.put)

        def done():
            pass

        worker.stop(None, done)
        self.assertIs(posted.get(timeout=5), done)

    def test_write_cannot_emit_control_characters(self):
        with mock.patch("sys.stdout") as stdout:
            app.write("a\nb\r")
        stdout.write.assert_called_once_with("a b ")


class ConfigTest(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp, "brook/config.toml")
            if text is not None:
                path.parent.mkdir()
                path.write_text(text)
            return config.load(path)

    def test_defaults_are_created(self):
        settings = self.load(None)
        self.assertEqual(settings["keywords"], {"start": "brook start", "stop": "brook stop"})
        self.assertEqual(settings["transcription"], {"language": "it", "threads": 4})

    def test_errors_name_the_line(self):
        for text, expected in (
                ('[transcription]\nthreads = "4"', r"line 2 \(threads.*above 0"),
                ('[keywords]\n\nstart = "Brook!"', r"line 3.*lowercase words"),
                ('[keywords]\nstop = "brook start"', r"line 2.*different"),
                ('[audio]\nnope = ""', r"line 2.*unknown key"),
                ("[nope]", r"line 1.*unknown section"),
                ("[audio]\ndevice = ", r"line 2"),
                ('\nnope = 1', r"line 2 \(nope.*unknown section"),
                ("audio = 3", r"line 1.*expected a \[audio\] section"),
                ('\naudio.device = 3', r"line 2.*device name"),
                ('audio.nope = ""', r"line 1.*unknown key"),
                ('\naudio = {device = 3}', r"line 2.*device name")):
            with self.subTest(text), self.assertRaisesRegex(config.ConfigError, expected):
                self.load(text)


def speak(text, voice="awb"):
    return subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", f"flite=text='{text}':voice={voice}",
         "-ar", "16000", "-ac", "1", "-f", "s16le", "-"], capture_output=True, check=True).stdout


@unittest.skipUnless(app.VOSK_MODEL.is_dir() and app.NEMOTRON.is_dir(), "models not downloaded")
class RealModelsTest(unittest.TestCase):
    """English synthetic speech: checks the plumbing and the cut, not real-world accuracy."""

    @classmethod
    def setUpClass(cls):
        try:
            cls.sentence = speak("today I want to open the terminal and write a small program")
            cls.after = speak("this must never appear")
            cls.start, cls.stop = speak("brook start"), speak("brook stop")
        except (OSError, subprocess.CalledProcessError):
            raise unittest.SkipTest("ffmpeg with flite is not available")
        cls.recognizers = staticmethod(app.keyword_recognizers("brook start", "brook stop"))
        cls.speech = app.speech_model(4)

    def test_start_dictate_stop(self):
        output = []
        transcribe = Transcriber(self.speech, output.append, "brook start", "brook stop", "en")
        states = []
        engine = Engine("brook start", "brook stop", self.recognizers, transcribe, states.append)
        # No pause after the start phrase.
        data = (silence(1) + self.start + self.sentence + silence(1) + self.stop + silence(1.5)
                + self.after + silence(3))
        for offset in range(0, len(data), 3200):
            engine.feed(data[offset:offset + 3200])
        text = "".join(output)
        self.assertEqual(states, [State.IDLE, State.DICTATING, State.FINALIZING, State.IDLE],
                         text)
        self.assertIn("open the terminal", text)
        self.assertIn("small program", text)
        for forbidden in ("brook", "stop", "never", "appear", "\n", "\r"):
            self.assertNotIn(forbidden, text.lower())


if __name__ == "__main__":
    unittest.main()
