"""The top bar and the tray icon."""

import locale
import os
import signal
import sys
import tomllib
from pathlib import Path

from PySide6.QtCore import QPoint, QRectF, QSettings, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QGuiApplication,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSystemTrayIcon,
    QWidget,
)

from brook import config, ipc
from brook.controller import Controller, appearance

LOGO = Path(__file__).parent / "assets/logo.svg"
WIDTH, HEIGHT = 268, 44
STYLE = """
QLabel { color: white; font-size: 13px; }
QPushButton { color: white; background: #444444; border: none; border-radius: 5px;
              font-size: 12px; min-height: 28px; max-height: 28px; }
QPushButton:hover { background: #666666; }
QPushButton:disabled { color: #777777; }
QPushButton#close { color: #e74c3c; background: transparent; font-size: 21px; font-weight: bold; }
QPushButton#close:hover { color: white; background: #e74c3c; }
"""


class Bar(QWidget):
    changed = Signal()  # emitted from other threads; Qt queues it to this one

    def __init__(self, controller, menu, position_store):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("brook")
        self.setStyleSheet(STYLE)
        self.setFixedSize(WIDTH, HEIGHT)
        self.controller, self.menu, self.store = controller, menu, position_store
        self.grabbed = None  # where the drag started, relative to the window

        logo = QLabel()
        logo.setPixmap(icon().pixmap(32, 32))
        self.language = self._button(30, "Dictation language (from the next dictation)",
                                     self._toggle_language)
        self.dot = QLabel()
        self.dot.setFixedSize(10, 10)
        self.label = QLabel()
        self.power = self._button(28, "", lambda: controller.switch(not controller.wanted))
        self.power.setIconSize(QSize(20, 20))
        close = self.close_button = self._button(22, "Hide bar (click the tray icon to show it)",
                                                 self.hide)
        close.setObjectName("close")
        close.setText("\u00d7")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.setSpacing(6)
        for widget in (logo, self.language, self.dot):
            layout.addWidget(widget)
        layout.addWidget(self.label, 1)
        layout.addWidget(self.power)
        layout.addWidget(close)

        self.changed.connect(self.refresh)
        self.refresh()
        self._place()

    def _button(self, width, tooltip, action):
        button = QPushButton()
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setFixedWidth(width)
        button.setToolTip(tooltip)
        button.clicked.connect(action)
        return button

    def tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:  # left click
            self.show()

    def _toggle_language(self):
        self.controller.set_language("en" if self.controller.language == "it" else "it")

    def refresh(self):
        controller = self.controller
        colour, text = appearance(controller.state, controller.error)
        self.dot.setStyleSheet(f"background: {colour}; border-radius: 5px;")
        self.label.setText(text)
        self.label.setToolTip(controller.error[1] if controller.error else text)
        self.language.setText("A" if controller.language == "auto" else controller.language.upper())
        # The icon shows the state; tooltip and accessible name say what a click does.
        self.power.setIcon(microphone_icon(muted=not controller.wanted))
        action = "Turn listening off" if controller.wanted else "Turn listening on"
        self.power.setToolTip(action)
        self.power.setAccessibleName(action)
        self.power.setEnabled(not controller.failed)

    def _place(self):
        saved = self.store.value("position")
        if not (isinstance(saved, QPoint)
                and any(s.availableGeometry().contains(saved) for s in QGuiApplication.screens())):
            area = QGuiApplication.primaryScreen().availableGeometry()
            saved = QPoint(area.x() + (area.width() - WIDTH) // 2, area.y())
        self.move(saved)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(30, 30, 30, 235))
        painter.drawRoundedRect(self.rect(), 11, 11)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.grabbed = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event):
        if self.grabbed is not None:
            self.move(event.globalPosition().toPoint() - self.grabbed)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.grabbed is not None:
            self.grabbed = None
            self.store.setValue("position", self.pos())

    def contextMenuEvent(self, event):
        self.menu.popup(event.globalPos())


def icon():
    renderer = QSvgRenderer(str(LOGO))
    if not renderer.isValid():
        return QIcon.fromTheme("audio-input-microphone")
    result = QIcon()
    for size in (16, 22, 24, 28, 32, 48, 64, 128):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("white"))  # the logo is black on transparent
        backing = QPainterPath()
        backing.addRoundedRect(QRectF(pixmap.rect()), size / 8, size / 8)
        painter.drawPath(backing)
        painter.setClipPath(backing)  # the zoomed art reaches the edges
        renderer.render(painter, QRectF(pixmap.rect()))
        painter.end()
        result.addPixmap(pixmap)
    return result


def microphone_icon(muted):
    """A white microphone, struck through in red when muted."""
    pixmap = QPixmap(40, 40)  # twice the icon size, for high-DPI screens
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("white"))
    painter.drawRoundedRect(QRectF(14, 3, 12, 22), 6, 6)  # capsule
    pen = QPen(QColor("white"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawArc(QRectF(9, 9, 22, 22), 180 * 16, 180 * 16)  # holder, angles in 1/16 deg
    painter.drawLine(20, 31, 20, 36)
    painter.drawLine(13, 36, 27, 36)
    if muted:
        pen.setColor(QColor("#e74c3c"))
        pen.setWidth(4)
        painter.setPen(pen)
        painter.drawLine(7, 5, 33, 35)
    painter.end()
    return QIcon(pixmap)


def open_configuration(controller):
    if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(config.PATH))):
        controller.report(("Cannot open", f"Open this file yourself: {config.PATH}"))


def reply(controller, command):
    """Answer a command from the control socket (runs on the socket thread)."""
    if command != "status":
        controller.switch(command == "start")
    if controller.state is None and not controller.failed:
        return "Loading..."
    if command != "status" and not controller.failed:
        return "Listening on" if command == "start" else "Listening off"
    if controller.error:
        return f"Error: {controller.error[0]} ({controller.error[1]})"
    return appearance(controller.state, None)[1]


def run():
    """Run the application until quit; return the exit status."""
    try:
        settings, problem = config.load(), None
    except (config.ConfigError, OSError) as error:
        settings, problem = tomllib.loads(config.DEFAULT), str(error)
    controller = Controller(settings)
    try:
        server = ipc.Server()  # the lock only: nothing is answered until the app is up
    except ipc.AlreadyRunning:
        print("brook is already running.", file=sys.stderr)
        return ipc.ALREADY_RUNNING_STATUS

    if os.environ.get("QT_QPA_PLATFORM") != "offscreen":  # offscreen: tests
        os.environ["QT_QPA_PLATFORM"] = "xcb"  # also under Wayland: position and stay-on-top
    app = QApplication(["brook"])
    # Qt adopts the user's locale; Vosk would then write "0,9" in its JSON results.
    locale.setlocale(locale.LC_NUMERIC, "C")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(icon())

    menu = QMenu()
    bar = Bar(controller, menu, QSettings("brook", "bar"))
    toggle = menu.addAction("")
    menu.addAction("Open configuration", lambda: open_configuration(controller))
    restart = []
    menu.addAction("Restart", lambda: (restart.append(True), app.quit()))
    menu.addAction("Quit", app.quit)
    toggle.triggered.connect(lambda: bar.setVisible(not bar.isVisible()))
    menu.aboutToShow.connect(
        lambda: toggle.setText("Hide bar" if bar.isVisible() else "Show bar"))
    toggle.setText("Hide bar" if settings["ui"]["show_bar"] else "Show bar")

    tray = QSystemTrayIcon(icon())
    tray.setContextMenu(menu)
    tray.activated.connect(bar.tray_activated)

    def tooltip():
        tray.setToolTip(f"brook: {appearance(controller.state, controller.error)[1]}")

    bar.changed.connect(tooltip)
    tooltip()
    tray.show()
    if settings["ui"]["show_bar"]:
        bar.show()

    controller.on_change = bar.changed.emit
    if problem:
        print(problem, file=sys.stderr)
        controller.fail("Config error", problem)
    else:
        controller.start()
    server.serve(lambda command: reply(controller, command))

    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, lambda *_: app.quit())
    wake = QTimer()  # Python runs signal handlers only when it gets to execute something
    wake.timeout.connect(lambda: None)
    wake.start(500)

    app.exec()
    bar.hide()  # closing may wait for the models to finish loading
    tray.hide()
    app.processEvents()
    controller.close()
    server.close()
    if restart:
        os.execv(sys.executable, [sys.executable, "-P", "-m", "brook"])  # same process for systemd
    return 0
