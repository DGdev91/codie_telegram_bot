"""Go through the whole setup in the window, with a fake Codie and a fake Telegram."""
import os
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import codie_bot
import codie_gui

codie_bot.CONFIG = Path(tempfile.mkdtemp()) / "config.json"
updates, opened = [], []


def fake_telegram(self, method, **params):
    if method == "getMe":
        if self.token == "1:bad":
            raise codie_bot.APIError(401, "Unauthorized")
        return {"id": 99, "username": "CodieBot"}
    if method == "getUpdates":
        time.sleep(0.02)
        return [updates.pop()] if updates else []


def fake_codie(self, method, path, body=None):
    if path == "/auth/bootstrap":
        return {"user_id": "u1"}
    if path == "/auth/pair/request":
        return {"challenge_id": "c1"}
    if body["pairing_code"] != "123456":
        raise codie_bot.APIError("INVALID_CODE")
    return {"local_secret": "secret"}


codie_bot.Telegram.__call__ = fake_telegram
codie_bot.Codie.request = fake_codie
codie_gui.find_codies = lambda: ["10.0.0.5"]
codie_gui.QDesktopServices.openUrl = lambda url: opened.append(url.toString())

app = codie_gui.QApplication([])
w = codie_gui.Window()


def wait(condition):
    end = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < end, "timed out"
        app.processEvents()
        time.sleep(0.01)


w.token.setText("1:bad"); w.connect_button.click()
wait(lambda: "Unauthorized" in w.telegram_status.text())
w.token.setText("1:good"); w.connect_button.click()
wait(lambda: "@CodieBot" in w.telegram_status.text())
assert not w.bot and not w.remove_button.isEnabled()

w.find_button.click()
wait(lambda: w.address.currentText() == "10.0.0.5")
w.pair_button.click()
wait(lambda: w.pairing)
w.code.setText("000000"); w.confirm_button.click()
wait(lambda: "INVALID_CODE" in w.codie_status.text())
w.code.setText("123456"); w.confirm_button.click()
wait(lambda: w.codie_status.text() == "Paired")
assert w.bot and codie_bot.load_config()["codie"]["url"] == "http://10.0.0.5:8081"

w.chat_buttons[0].click()
code = opened[0].removeprefix("https://t.me/CodieBot?start=")
updates.append({"update_id": 1, "message": {"message_id": 1, "text": f"/start {code}",
                                            "chat": {"id": 5, "type": "private", "first_name": "Ada"}}})
wait(lambda: w.chats.count() == 1)
assert w.chats.item(0).text() == "Ada" and w.bot.code != code
w.chats.setCurrentRow(0); w.remove_button.click()
wait(lambda: w.chats.count() == 0)
assert codie_bot.load_config()["chats"] == {}

# Changing language updates the texts already on screen, the bot's replies and the saved choice
assert w.language.currentData() == "en" and w.pair_button.text() == "Pair"
w.language.setCurrentIndex(w.language.findData("it"))
assert (w.pair_button.text(), w.telegram_status.text()) == ("Associa", "Connesso come @CodieBot")
assert codie_bot.tr("Someone") == "Qualcuno" and codie_bot.load_config()["language"] == "it"
w.bot.running = False
print("OK")
