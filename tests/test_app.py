"""Commands, bar and switch-off. No microphone, models or real display needed."""

import os
import queue
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from brook import __main__ as app_main
from brook import config, ipc, ui
from brook.controller import ORANGE, Background, Controller, appearance
from brook.engine import Engine, State

BLOCK = bytes(3200)


def settings():
    import tomllib
    return tomllib.loads(config.DEFAULT)


def wait_for(condition):
    deadline = time.monotonic() + 5
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("timed out")
        time.sleep(.01)


class SocketTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name, "brook.sock")
        patch = mock.patch.dict("os.environ", {"XDG_RUNTIME_DIR": temp.name})
        patch.start()
        self.addCleanup(patch.stop)

    def test_commands_permissions_and_single_instance(self):
        received = []
        self.assertIsNone(ipc.send("status"))
        server = ipc.Server()
        self.addCleanup(server.close)
        self.assertIsNone(ipc.send("start"))  # locked, but the app is not up yet
        server.serve(lambda command: received.append(command) or f"got {command}")
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        for command in ipc.COMMANDS:
            self.assertEqual(ipc.send(command), f"got {command}")
        self.assertEqual(ipc.send("hello"), "Unknown command")
        self.assertEqual(received, list(ipc.COMMANDS))
        with self.assertRaises(ipc.AlreadyRunning):
            ipc.Server()
        self.assertEqual(ipc.send("status"), "got status")  # the first one is untouched

    def test_stale_socket_is_replaced_and_close_cleans_up(self):
        leftover = "import socket, sys; socket.socket(socket.AF_UNIX).bind(sys.argv[1])"
        subprocess.run([sys.executable, "-c", leftover, str(self.path)], check=True)
        self.assertIsNone(ipc.send("status"))
        server = ipc.Server()
        server.serve(lambda command: "ok")
        self.assertEqual(ipc.send("status"), "ok")
        server.close()
        self.assertFalse(self.path.exists())
        self.assertIsNone(ipc.send("status"))

    def test_launch_waits_for_an_instance_started_at_the_same_time(self):
        other = mock.Mock(poll=lambda: ipc.ALREADY_RUNNING_STATUS)  # our child gave up
        with mock.patch("subprocess.Popen", return_value=other), \
                mock.patch.object(app_main, "SERVICE", self.path.with_name("none")), \
                mock.patch("brook.ipc.send", side_effect=[None, None, "Loading..."]):
            self.assertEqual(app_main.launch(), "Loading...")

    def test_launch_uses_the_installed_service(self):
        unit = self.path.with_name("brook.service")
        unit.touch()
        with mock.patch.object(app_main, "SERVICE", unit), \
                mock.patch("subprocess.run", return_value=mock.Mock(returncode=0)) as run, \
                mock.patch("subprocess.Popen") as popen, \
                mock.patch("brook.ipc.send", side_effect=[None, "Loading..."]):
            self.assertEqual(app_main.launch(), "Loading...")
        popen.assert_not_called()
        self.assertEqual([c.args[0][2] for c in run.call_args_list], ["reset-failed", "start"])


class MappingTest(unittest.TestCase):
    def test_states(self):
        for state, colour, label in (
                (State.OFF, "#888888", "Off"), (State.IDLE, "#2ecc71", "Waiting"),
                (State.DICTATING, "#e74c3c", "Typing"),
                (State.FINALIZING, "#f1c40f", "One moment..."),
                (None, "#f1c40f", "One moment...")):
            self.assertEqual(appearance(state, None), (colour, label))
            self.assertEqual(appearance(state, ("Mic lost", "x")), (ORANGE, "Mic lost"))


class FakeTranscriber:
    write = None
    language = "it"

    def __getattr__(self, name):
        return lambda *args: None


def loaded_controller():
    """A controller with everything but the models and the recorder."""
    controller = Controller(settings())
    controller.transcriber = FakeTranscriber()
    controller.worker = Background(controller.transcriber, controller.events.put,
                                   controller._typing_failed)
    recognizer = mock.Mock(AcceptWaveform=lambda block: False,
                           PartialResult=lambda: '{"partial": ""}')
    controller.engine = Engine("brook start", "brook stop", "brook send", lambda: recognizer,
                               controller.worker, controller._state)
    return controller


class ControllerTest(unittest.TestCase):
    def test_off_kills_the_recorder(self):
        popen = subprocess.Popen
        recorders = []

        def fake_parec(command, **options):
            recorders.append(popen(["sh", "-c", "exec cat /dev/zero"], **options))
            return recorders[-1]

        with mock.patch("shutil.which", return_value="parec"), \
                mock.patch("subprocess.Popen", fake_parec):
            controller = loaded_controller()
            controller.thread = threading.Thread(target=controller.run)
            controller.thread.start()
            try:
                wait_for(lambda: recorders)
                controller.switch(False)
                wait_for(lambda: controller.state is State.OFF)
                self.assertIsNone(controller.microphone)
                self.assertIsNotNone(recorders[0].poll())  # "Off" comes after the kill
                controller.switch(True)
                wait_for(lambda: len(recorders) == 2)
                controller.set_language("en")
                wait_for(lambda: controller.transcriber.language == "en")
            finally:
                controller.close()
        self.assertFalse(controller.worker.thread.is_alive())
        self.assertTrue(all(r.poll() is not None for r in recorders))

    def test_off_then_on_at_once_still_discards(self):
        controller = loaded_controller()
        controller.microphone = old = mock.Mock()
        controller.engine.transcriber = engine_calls = mock.Mock()
        controller.switch(False)
        controller.switch(True)  # both queued before the engine thread sees either
        with mock.patch("brook.controller.Microphone") as recorder:
            while not controller.events.empty():
                controller.events.get()()
        old.close.assert_called_once()
        engine_calls.discard.assert_called_once()
        self.assertIs(controller.microphone, recorder.return_value)

    def test_missing_parec_keeps_its_message(self):
        controller = loaded_controller()
        with mock.patch.object(controller, "load"), mock.patch("shutil.which", return_value=None):
            controller.start()
            controller.thread.join(5)
        self.assertEqual(controller.error[0], "Mic error")
        self.assertIn("apt install pulseaudio-utils", controller.error[1])

    def test_switching_off_does_not_wait_for_typing(self):
        typing, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        class Typing(FakeTranscriber):
            def write(self, text):
                typing.set()
                release.wait(5)

            def start(self):
                self.write("x")

        transcriber = Typing()
        worker = Background(transcriber, queue.Queue().put)
        worker.start()
        self.assertTrue(typing.wait(5))
        began = time.monotonic()
        worker.discard()
        self.assertLess(time.monotonic() - began, 1)

    def test_problems_show_until_the_next_dictation(self):
        controller = loaded_controller()
        controller.worker.on_problem("Typing failed (x): some words are missing.")
        self.assertEqual(controller.error[0], "Typing failed")
        controller._state(State.DICTATING)
        self.assertIsNone(controller.error)

    def test_startup_failure_is_reported_not_raised(self):
        controller = Controller(settings())
        with mock.patch.object(controller, "load", side_effect=SystemExit("Model missing: x")):
            controller.start()
            controller.thread.join(5)
        self.assertEqual(controller.error, ("Startup error", "Model missing: x"))
        controller.switch(True)
        self.assertFalse(controller.wanted)
        self.assertEqual(ui.reply(controller, "start"), "Error: Startup error (Model missing: x)")


class BarTest(unittest.TestCase):
    def test_bar_follows_the_controller(self):
        app = QApplication.instance() or QApplication([])
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = QSettings(str(Path(temp.name, "bar.ini")), QSettings.Format.IniFormat)
        controller = Controller(settings())
        bar = ui.Bar(controller, QMenu(), store)
        controller.on_change = bar.changed.emit
        self.assertEqual(ui.reply(controller, "status"), "Loading...")
        self.assertEqual((bar.label.text(), bar.language.text()), ("One moment...", "IT"))
        self.assertEqual((bar.width(), bar.height()), (268, 44))

        # A change from another thread reaches the widgets through the Qt queue.
        thread = threading.Thread(target=controller._state, args=(State.DICTATING,))
        thread.start()
        thread.join()
        app.processEvents()
        self.assertEqual(bar.label.text(), "Typing")
        self.assertIn("#e74c3c", bar.dot.styleSheet())

        controller.language = "auto"
        bar.refresh()
        self.assertEqual(bar.language.text(), "A")
        controller.language = "it"
        bar.language.click()
        self.assertEqual((controller.language, bar.language.text()), ("en", "EN"))
        bar.power.click()
        self.assertFalse(controller.wanted)
        self.assertEqual(bar.power.toolTip(), "Turn listening on")
        self.assertEqual(bar.power.accessibleName(), "Turn listening on")
        self.assertNotEqual(ui.microphone_icon(True).pixmap(40).toImage(),
                            ui.microphone_icon(False).pixmap(40).toImage())

        # "x" only hides the bar; a left click on the tray icon brings it back.
        bar.show()
        bar.close_button.click()
        self.assertFalse(bar.isVisible())
        bar.tray_activated(QSystemTrayIcon.ActivationReason.Context)
        self.assertFalse(bar.isVisible())
        bar.tray_activated(QSystemTrayIcon.ActivationReason.Trigger)
        self.assertTrue(bar.isVisible())
        self.assertEqual(bar.close_button.focusPolicy(), Qt.FocusPolicy.NoFocus)
        bar.hide()

        # The logo renders: black art on a white backing, at tray size.
        image = ui.icon().pixmap(22, 22).toImage()
        lightness = [image.pixelColor(x, y).lightness() for x in range(22) for y in range(22)]
        self.assertLess(min(lightness), 60)
        self.assertGreater(max(lightness), 200)


if __name__ == "__main__":
    unittest.main()
