"""Graphical interface: connects the Telegram bot, pairs Codie and manages the chats.

Run: python3 codie_gui.py   (Windows: py codie_gui.py)
"""
import ipaddress
import os
import socket
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtNetwork import QNetworkInterface
from PySide6.QtWidgets import (QApplication, QComboBox, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

import translations
from codie_bot import NETWORK_ERRORS, APIError, Bot, Codie, Telegram, load_config, save_config, valid_token
from translations import LANGUAGES, set_language, tr


def find_codies():
    """Addresses of the Codies on the local networks."""
    # ponytail: tries port 8081 on the 254 neighbours of each address instead of mDNS, whose
    # replies are often dropped by firewalls. Larger networks or other ports: type the address.
    networks = set()
    for address in QNetworkInterface.allAddresses():
        ip = ipaddress.ip_address(address.toString().split("%")[0])
        if ip.version == 4 and ip.is_private and not ip.is_loopback and not ip.is_link_local:
            networks.add(ipaddress.ip_network(f"{ip}/24", strict=False))

    def is_codie(ip):
        try:
            socket.create_connection((ip, 8081), timeout=1.5).close()
            return "user_id" in Codie.at(ip).request("GET", "/auth/bootstrap")
        except (APIError, *NETWORK_ERRORS):
            return False

    ips = [str(ip) for network in networks for ip in network.hosts()]
    with ThreadPoolExecutor(128) as pool:
        return [ip for ip, found in zip(ips, pool.map(is_codie, ips)) if found]


def button(on_click):
    b = QPushButton()
    b.clicked.connect(lambda: on_click())
    return b


def row(*widgets):
    layout = QHBoxLayout()
    for w in widgets:
        layout.addWidget(w)
    return layout


class Window(QWidget):
    in_gui = Signal(object)  # runs a function in the interface's thread

    def __init__(self):
        super().__init__()
        self.in_gui.connect(self.run_in_gui)
        self.cfg, self.me, self.bot = load_config(), None, None
        self.pairing = None  # (Codie, challenge ID) while waiting for the code
        self.setWindowTitle("Codie Telegram Bot")
        self.resize(560, 680)

        self.texts = {}  # (widget, setter name) -> English text and values, to change language live

        self.language = QComboBox()
        for code, name in LANGUAGES.items():
            self.language.addItem(name, code)
        self.language.setCurrentIndex(self.language.findData(translations.current))
        self.language.currentIndexChanged.connect(self.change_language)

        self.token = QLineEdit(self.cfg.get("token", ""), placeholderText="123456:ABC...")
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.token.returnPressed.connect(self.connect_telegram)
        self.connect_button = button(self.connect_telegram)
        self.telegram_status = QLabel(wordWrap=True)
        help_text = QLabel(wordWrap=True, openExternalLinks=True)

        self.address = QComboBox(editable=True)
        self.address.setEditText(self.cfg.get("codie", {}).get("url", "").removeprefix("http://"))
        self.address.setSizePolicy(self.token.sizePolicy())
        self.find_button = button(self.find)
        self.pair_button = button(self.pair)
        self.code = QLineEdit()
        self.code.returnPressed.connect(self.confirm)
        self.confirm_button = button(self.confirm)
        self.codie_status = QLabel(wordWrap=True)

        self.chats = QListWidget()
        self.chat_buttons = [button(partial(self.open_link, "start")), button(partial(self.open_link, "startgroup")),
                             button(self.copy_command)]
        self.remove_button = button(self.remove_chat)

        self.log = QPlainTextEdit(readOnly=True, maximumBlockCount=500)

        layout = QVBoxLayout(self)
        layout.addWidget(self.language, alignment=Qt.AlignmentFlag.AlignRight)
        boxes = []
        for items in (
            (help_text, row(self.token, self.connect_button), self.telegram_status),
            (row(self.address, self.find_button, self.pair_button), row(self.code, self.confirm_button),
             self.codie_status),
            (self.chats, row(*self.chat_buttons, self.remove_button)),
            (self.log,),
        ):
            box = QGroupBox()
            inner = QVBoxLayout(box)
            for item in items:
                inner.addWidget(item) if isinstance(item, QWidget) else inner.addLayout(item)
            layout.addWidget(box)
            boxes.append(box)

        boxes[0].setTitle("1. Telegram")
        boxes[1].setTitle("2. Codie")
        self.show_text(boxes[2], "3. Authorized chats", "setTitle")
        self.show_text(boxes[3], "Log", "setTitle")
        self.show_text(help_text, "Open {link} on Telegram, send /newbot and paste the token here.",
                       link='<a href="https://t.me/BotFather">@BotFather</a>')
        self.show_text(self.connect_button, "Connect")
        self.show_text(self.telegram_status, "Not connected")
        self.show_text(self.address.lineEdit(), "IP address", "setPlaceholderText")
        self.show_text(self.find_button, "Find")
        self.show_text(self.pair_button, "Pair")
        self.show_text(self.code, "Code shown on Codie's screen", "setPlaceholderText")
        self.show_text(self.confirm_button, "Confirm")
        self.show_text(self.codie_status, "Paired" if "codie" in self.cfg else
                       "Not paired. Turn on and unlock Codie, then press Find.")
        self.show_text(self.chat_buttons[0], "Authorize private chat")
        self.show_text(self.chat_buttons[1], "Add to a group")
        self.show_text(self.chat_buttons[2], "Copy command")
        self.show_text(self.chat_buttons[2], "For a group the bot is already in: paste the command there", "setToolTip")
        self.show_text(self.remove_button, "Remove")

        self.show_code_field(False)
        self.refresh_chats()
        if self.cfg.get("token"):
            self.connect_telegram()

    def show_text(self, widget, text, setter="setText", **values):
        self.texts[widget, setter] = text, values
        getattr(widget, setter)(tr(text, **values))

    def change_language(self):
        set_language(self.language.currentData())
        save_config(self.cfg, language=translations.current)
        for (widget, setter), (text, values) in self.texts.items():
            getattr(widget, setter)(tr(text, **values))

    @Slot(object)
    def run_in_gui(self, func):
        func()

    def background(self, func, done):
        """Run func in a thread, then done(result, error) in the interface's thread."""
        def work():
            try:
                result, error = func(), None
            except Exception as e:
                result, error = None, e
            self.in_gui.emit(partial(done, result, error))
        threading.Thread(target=work, daemon=True).start()

    # --- Telegram ---

    def connect_telegram(self):
        token = self.token.text().strip()
        if self.me and token == self.cfg.get("token") or not self.connect_button.isEnabled():
            return
        if not valid_token(token):
            self.show_text(self.telegram_status, "The token isn't in the right format (123456:ABC...).")
            return
        self.connect_button.setEnabled(False)
        self.show_text(self.telegram_status, "Connecting...")
        self.background(lambda: Telegram(token)("getMe"), partial(self.telegram_connected, token))

    def telegram_connected(self, token, me, error):
        self.connect_button.setEnabled(True)
        if error:
            self.show_text(self.telegram_status, "Connection failed: {error}", error=error)
            if isinstance(error, NETWORK_ERRORS) and token == self.cfg.get("token"):
                QTimer.singleShot(5000, self.connect_telegram)  # started before the network was ready
            return
        if self.bot:
            self.bot.running, self.bot = False, None
        self.me = me
        save_config(self.cfg, token=token)
        self.show_text(self.telegram_status, "Connected as @{name}", name=me["username"])
        self.start_bot()

    # --- Codie ---

    def show_code_field(self, visible):
        self.code.setVisible(visible)
        self.confirm_button.setVisible(visible)
        if visible:
            self.code.clear()
            self.code.setFocus()

    def find(self):
        self.find_button.setEnabled(False)
        self.show_text(self.codie_status, "Searching the local network...")
        self.background(find_codies, self.found)

    def found(self, addresses, error):
        self.find_button.setEnabled(True)
        if not addresses:
            if error:
                self.show_text(self.codie_status, "Search failed: {error}", error=error)
            else:
                self.show_text(self.codie_status, "No Codie found. Check that it is on and on this network, or type "
                                                  "its IP address.")
            return
        self.address.clear()
        self.address.addItems(addresses)
        self.show_text(self.codie_status, "Found. Press Pair." if len(addresses) == 1 else
                       "Found {count}: choose one, then press Pair.", count=len(addresses))

    def pair(self):
        if not self.address.currentText().strip():
            self.show_text(self.codie_status, "Press Find or type Codie's IP address.")
            return
        codie = Codie.at(self.address.currentText())
        self.pair_button.setEnabled(False)
        self.show_text(self.codie_status, "Contacting Codie...")
        self.background(codie.pair_request, partial(self.pair_requested, codie))

    def pair_requested(self, codie, challenge, error):
        self.pair_button.setEnabled(True)
        self.show_code_field(not error)
        self.pairing = None if error else (codie, challenge)
        self.show_text(self.codie_status, "Pairing failed: {error}" if error else
                       "Enter the code shown on Codie's screen (valid for 5 minutes).", error=error)

    def confirm(self):
        code = self.code.text().strip()
        if not code or not self.confirm_button.isEnabled():
            return
        codie, challenge = self.pairing
        self.confirm_button.setEnabled(False)
        self.background(partial(codie.pair_confirm, challenge, code), partial(self.paired, codie))

    def paired(self, codie, _, error):
        self.confirm_button.setEnabled(True)
        if error:
            self.show_text(self.codie_status, "Pairing failed: {error}. Check the code, or press Pair for a new one.",
                           error=error)
            return
        self.show_code_field(False)
        save_config(self.cfg, codie=codie.cred)
        self.show_text(self.codie_status, "Paired")
        if self.bot:
            self.bot.codie = codie
        self.start_bot()

    # --- Bot and chats ---

    def start_bot(self):
        if self.bot or not self.me or "codie" not in self.cfg:
            return
        self.bot = Bot(Telegram(self.cfg["token"]), self.me, Codie(self.cfg["codie"]), self.cfg,
                       log=lambda *a: self.in_gui.emit(partial(self.log.appendPlainText, " ".join(map(str, a)))),
                       on_change=lambda bot: self.in_gui.emit(self.refresh_chats))
        threading.Thread(target=self.bot.run, daemon=True).start()
        self.log.appendPlainText(tr("Bot @{name} is running. Keep this window open.", name=self.me["username"]))
        self.refresh_chats()

    def refresh_chats(self):
        self.chats.clear()
        for chat_id, name in self.cfg["chats"].items():
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, chat_id)
            self.chats.addItem(item)
        for b in (*self.chat_buttons, self.remove_button):
            b.setEnabled(bool(self.bot))

    def open_link(self, kind):
        # Telegram sends the bot "/start CODE", which authorizes the chat.
        QDesktopServices.openUrl(QUrl(f"https://t.me/{self.me['username']}?{kind}={self.bot.code}"))

    def copy_command(self):
        QApplication.clipboard().setText(self.bot.authorize_command)
        self.log.appendPlainText(tr("Command copied: paste it in the group."))

    def remove_chat(self):
        if item := self.chats.currentItem():
            self.bot.set_chats(remove=item.data(Qt.ItemDataRole.UserRole))


def main():
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("assets") / "icon.png")))
    if getattr(sys, "frozen", False) and sys.platform == "linux":
        # PyInstaller points this at its own libraries, which would break the browser we open.
        original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
        os.environ.pop("LD_LIBRARY_PATH", None)
        if original:
            os.environ["LD_LIBRARY_PATH"] = original
    window = Window()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
