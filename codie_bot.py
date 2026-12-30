"""Bridge between Codie (CODE27, local HTTP API 1.6.0) and a Telegram bot.

This file also works on its own, without a graphical interface (see codie_gui.py):
python3 codie_bot.py   (Windows: py codie_bot.py)
The first run asks for the bot token and Codie's IP; later runs read config.json.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import ssl
import sys
import threading
import time
import urllib.request
import uuid
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError

from translations import set_language, tr

try:
    import certifi
except ImportError:  # optional: only the packaged app really needs it
    certifi = None


def config_path():
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().with_name("config.json")
    # Packaged app: its own folder is temporary or read-only.
    if sys.platform == "win32":
        base = Path(os.environ["APPDATA"])
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "codie-telegram-bot" / "config.json"


CONFIG = config_path()
CONFIG_LOCK = threading.RLock()  # the interface and the bot run in different threads
API = "/v1/api"
TURN_TIMEOUT = 180  # max seconds to wait for a reply
BUSY_TIMEOUT = 60   # seconds to keep retrying while Codie is already talking
NETWORK_ERRORS = (OSError, HTTPException)

ERRORS = {
    "DEVICE_BUSY": "Codie is busy with another conversation, try again shortly.",
    "DEVICE_BLOCKED": "Codie's screen is off or locked: wake it up first.",
    "AMBIENT_MODE_BLOCKED": "Codie is in a mode that doesn't allow conversation.",
    "TOKEN_QUOTA_EXCEEDED": "Codie has used up its AI token quota.",
    "TIMEOUT": "Codie is taking too long, so I cancelled the request.",
}
PAIRING_LOST = {"LOCAL_SECRET_MISMATCH", "LOCAL_USER_MISMATCH", "LOCAL_SESSION_EXPIRED"}


def log(*args):
    print(*args, flush=True)


class APIError(Exception):
    def __init__(self, code, message="", reason=""):
        super().__init__(f"{code}: {message} {reason}".strip())
        self.code, self.reason = code, reason or ""


def http_json(opener, method, url, body, headers, timeout):
    """Return the response JSON, including for HTTP error statuses."""
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with opener.open(req, timeout=timeout) as res:
            raw = res.read()
    except HTTPError as e:
        with e:
            raw, status = e.read(), e.code
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise APIError(f"HTTP_{status}") from None
        return {**data, "success": False, "http_status": status}
    try:
        return json.loads(raw)
    except ValueError:
        raise APIError("INVALID_RESPONSE") from None


class Codie:
    # Codie is on the local network: never go through a system proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def __init__(self, cred):
        self.cred = cred  # url, user_id, local_secret, local_session_id

    def request(self, method, path, body=None):
        path = API + path
        data = b"" if body is None else json.dumps(body).encode()
        headers = {"Content-Type": "application/json"} if data else {}
        if self.cred.get("local_secret"):
            ts, nonce = str(int(time.time())), str(uuid.uuid4())
            mode, digest = "json" if data else "empty", hashlib.sha256(data).hexdigest()
            user = self.cred["user_id"]
            canonical = "|".join((method, path, ts, nonce, mode, digest, user))
            headers.update({
                "X-Local-Sig": hmac.new(self.cred["local_secret"].encode(), canonical.encode(), hashlib.sha256).hexdigest(),
                "X-Local-Timestamp": ts, "X-Local-Nonce": nonce, "X-Local-Payload-Mode": mode,
                "X-Local-Body-Hash": digest, "X-Local-User-Id": user,
            })
            if self.cred.get("local_session_id"):
                headers["X-Local-Session-Id"] = self.cred["local_session_id"]
        res = http_json(self.opener, method, self.cred["url"] + path, data or None, headers, 15)
        if res.get("success") is False:
            raise APIError(res.get("code") or f"HTTP_{res.get('http_status')}",
                           res.get("message") or res.get("error") or "", res.get("reason"))
        return res.get("data") or {}

    @classmethod
    def at(cls, address):
        """Unpaired Codie at an address typed by the user: IP, IP:port or URL."""
        host = re.sub(r"^https?://|/.*$", "", address.strip())
        return cls({"url": f"http://{host if ':' in host else host + ':8081'}"})

    def pair_request(self):
        """Show a pairing code on Codie's screen; return the challenge ID."""
        self.cred["user_id"] = self.request("GET", "/auth/bootstrap")["user_id"]
        return self.request("POST", "/auth/pair/request", {})["challenge_id"]

    def pair_confirm(self, challenge, code):
        # "permanent": "session" credentials expire after 12 hours or when Codie restarts.
        got = self.request("POST", "/auth/pair/confirm", {
            "challenge_id": challenge, "pairing_code": code, "auth_scope": "permanent"})
        self.cred.update(local_secret=got["local_secret"], local_session_id=got.get("local_session_id") or "")

    def ask(self, text, trusted, on_wait=lambda: None):
        give_up, woken = time.monotonic() + BUSY_TIMEOUT, False
        while True:
            try:
                return self._turn(text, trusted, on_wait)
            except APIError as e:
                if e.code == "DEVICE_BUSY" and time.monotonic() < give_up:
                    on_wait()
                    time.sleep(4)
                elif e.code == "DEVICE_BLOCKED" and "screen_off" in e.reason and trusted and not woken:
                    woken = True
                    self.request("PUT", "/data/user/device/screen", {"on": True})
                    time.sleep(2)
                else:
                    raise

    def _turn(self, text, trusted, on_wait):
        turn = self.request("POST", "/data/user/chat/turns", {
            "request_id": str(uuid.uuid4()),
            "slot": self.request("GET", "/data/user/slot")["slot_number"],
            "input": {"type": "text", "text": text},
            "output": {"speech": "none"},
            "interrupt": False,  # don't cut off someone talking to Codie in person
            # Security: group members must not be able to trigger tools (lights,
            # alarms, integrations) or write to long-term memory.
            "tools": "all" if trusted else "none",
            "retention": "full" if trusted else "chat",
        })
        path = f"/data/user/chat/turns/{turn['turn_id']}"
        deadline, polls = time.monotonic() + TURN_TIMEOUT, 0
        while time.monotonic() < deadline:
            if turn.get("state") == "completed":
                return (turn.get("assistant_text") or "").strip()
            if turn.get("state") in ("failed", "cancelled"):
                err = turn.get("error") or {}
                raise APIError(err.get("code") or turn["state"], err.get("message", ""), err.get("reason"))
            if polls % 4 == 0:
                on_wait()
            polls += 1
            time.sleep(1)
            try:
                turn = self.request("GET", path)
            except NETWORK_ERRORS:
                pass  # brief Wi-Fi glitch: the reply can still be read from Codie
        try:
            self.request("POST", path + "/cancel")
        except (APIError, *NETWORK_ERRORS):
            pass
        raise APIError("TIMEOUT")


class Telegram:
    # A packaged app can't rely on finding the system's certificates: add certifi's.
    context = ssl.create_default_context()
    if certifi:
        context.load_verify_locations(certifi.where())
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context))

    def __init__(self, token):
        self.token = token

    def __call__(self, method, **params):
        while True:
            res = http_json(self.opener, "POST", f"https://api.telegram.org/bot{self.token}/{method}",
                            json.dumps(params).encode(), {"Content-Type": "application/json"},
                            params.get("timeout", 0) + 20)
            if res.get("ok"):
                return res["result"]
            wait = (res.get("parameters") or {}).get("retry_after")
            if not wait:
                raise APIError(res.get("error_code", "TELEGRAM"), res.get("description", ""))
            time.sleep(wait)


class Bot:
    def __init__(self, tg, me, codie, cfg, log=log, on_change=lambda bot: None):
        """on_change is called when the authorization code or the chat list changes."""
        self.tg, self.me, self.codie, self.cfg = tg, me, codie, cfg
        self.log, self.on_change, self.running = log, on_change, True
        self.new_code()

    def new_code(self):
        self.code = secrets.token_hex(4)
        self.on_change(self)

    @property
    def authorize_command(self):
        return f"/authorize@{self.me['username']} {self.code}"

    def set_chats(self, add=None, remove=None):
        """Authorize the chats in add ({id: name}) and revoke the one in remove."""
        with CONFIG_LOCK:
            chats = {**self.cfg["chats"], **(add or {})}
            chats.pop(remove, None)
            save_config(self.cfg, chats=chats)
        self.on_change(self)

    def reply(self, msg, text):
        extra = {"message_thread_id": msg["message_thread_id"]} if msg.get("is_topic_message") else {}
        # The limit is 4096 UTF-16 units: 2048 characters always fit, even if all are emoji.
        for i in range(0, len(text), 2048):
            self.tg("sendMessage", chat_id=msg["chat"]["id"], text=text[i:i + 2048],
                    reply_parameters={"message_id": msg["message_id"], "allow_sending_without_reply": True}, **extra)

    def typing(self, msg):
        extra = {"message_thread_id": msg["message_thread_id"]} if msg.get("is_topic_message") else {}
        try:
            self.tg("sendChatAction", chat_id=msg["chat"]["id"], action="typing", **extra)
        except (APIError, *NETWORK_ERRORS):
            pass  # cosmetic only

    def handle(self, msg):
        chat, chats = msg["chat"], self.cfg["chats"]
        chat_id = str(chat["id"])  # JSON keys are strings
        private = chat["type"] == "private"
        if "migrate_to_chat_id" in msg:  # group upgraded to supergroup: its ID changes
            if chat_id in chats:
                self.set_chats(add={str(msg["migrate_to_chat_id"]): chats[chat_id]}, remove=chat_id)
            return

        text, mentions = re.subn(rf"@{self.me['username']}\b", "", msg.get("text", ""), flags=re.I)
        text = text.strip()
        to_bot = (msg.get("reply_to_message") or {}).get("from", {}).get("id") == self.me["id"]
        if not (private or mentions or to_bot):
            return

        auth = re.fullmatch(r"/(?:authorize|start)\s+(\S+)", text)
        if auth and hmac.compare_digest(auth[1].encode(), self.code.encode()):
            self.set_chats(add={chat_id: chat.get("title") or chat.get("first_name") or chat_id})
            self.reply(msg, tr("Chat authorized: you can now talk to Codie."))
            self.new_code()  # the old code is visible to the whole group
            return
        if chat_id not in chats:
            self.reply(msg, tr("Chat not authorized. You need the code shown by the program."))
            return
        if re.match(r"/(start|help|authorize)\b", text):
            self.reply(msg, tr("Write to me and Codie will reply. In groups, mention me (@{name}) or reply to one "
                               "of my messages.", name=self.me["username"]))
            return
        if not text:
            if private:
                self.reply(msg, tr("I only understand text messages for now."))
            return

        if not private:
            one_line = lambda s: " ".join(str(s).split())
            title = one_line(chat.get("title", ""))
            who = one_line(msg.get("from", {}).get("first_name") or tr("Someone"))
            group = tr('Telegram group "{title}"', title=title)
            text = f"[{group}] {who}: {text}"
        try:
            answer = self.codie.ask(text, private, lambda: self.typing(msg)) \
                or tr("(Codie didn't say anything)")
        except APIError as e:
            self.log(tr("Codie error:"), e)
            if e.code in PAIRING_LOST:
                self.log(tr("Pairing is no longer valid: pair Codie again."))
            answer = tr(ERRORS[e.code]) if e.code in ERRORS else \
                tr("Codie returned an error ({code}).", code=e.code)
        except NETWORK_ERRORS as e:
            self.log(tr("Codie unreachable:"), e)
            answer = tr("I can't reach Codie: is it on and connected to the network?")
        self.reply(msg, answer)

    def run(self):
        offset = 0
        while self.running:
            try:
                updates = self.tg("getUpdates", offset=offset, timeout=50, allowed_updates=["message"])
            except (APIError, *NETWORK_ERRORS) as e:
                self.log("Telegram:", e)
                time.sleep(5)
                continue
            # ponytail: one message at a time, Codie only handles one conversation anyway.
            for u in updates:
                if not self.running:  # stopped: Telegram keeps the unconfirmed messages
                    return
                offset = u["update_id"] + 1
                try:
                    if "message" in u:
                        self.handle(u["message"])
                except Exception as e:  # one bad message must not stop the bot
                    self.log(f"Unhandled message: {type(e).__name__}: {e}")


def load_config():
    cfg = json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
    chats = cfg.setdefault("chats", {})
    if isinstance(chats, list):  # first version: IDs without names
        cfg["chats"] = {str(i): str(i) for i in chats}
    set_language(cfg.get("language"))
    return cfg


def save_config(cfg, **changes):
    # Contains secrets: readable only by the user, and replaced atomically.
    with CONFIG_LOCK:
        cfg.update(changes)
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        os.replace(tmp, CONFIG)


def valid_token(token):
    return re.fullmatch(r"\d+:[\w-]+", token)


def main():
    sys.stdout.reconfigure(errors="replace")  # non-UTF-8 Windows consoles
    cfg = load_config()

    token = cfg.get("token") or input("Bot token (from @BotFather): ").strip()
    if not valid_token(token):
        sys.exit("The token isn't in the right format (123456:ABC...).")
    tg = Telegram(token)
    while True:
        try:
            me = tg("getMe")
            break
        except APIError as e:
            sys.exit(f"Telegram rejected the token: {e}")
        except NETWORK_ERRORS as e:  # autostarted before the network is ready
            log("Telegram unreachable, retrying:", e)
            time.sleep(5)
    save_config(cfg, token=token)

    if "codie" not in cfg:
        codie = Codie.at(input("Codie's IP address: "))
        try:
            challenge = codie.pair_request()
            codie.pair_confirm(challenge, input("Code shown on Codie's screen: ").strip())
        except (APIError, *NETWORK_ERRORS) as e:
            sys.exit(f"Pairing with Codie failed: {e}")
        save_config(cfg, codie=codie.cred)

    log(f"Bot @{me['username']} is running. Press Ctrl+C to quit.")
    Bot(tg, me, Codie(cfg["codie"]), cfg, on_change=lambda bot: log(
        f"To authorize a chat or group, send this message in it:\n  {bot.authorize_command}")).run()


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nClosed.")
