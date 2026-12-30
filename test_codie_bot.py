"""Test the bridge with a fake Codie (which verifies signatures) and a fake Telegram."""
import hashlib
import hmac
import json
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import codie_bot
from codie_bot import Bot, Codie

codie_bot.time.sleep = lambda s: None
codie_bot.CONFIG = Path(tempfile.mkdtemp()) / "new" / "config.json"
turns, fail_next, screen = [], [], []


class FakeCodie(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def out(self, status, data):
        raw = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do(self):
        h, body = self.headers, self.rfile.read(int(self.headers.get("Content-Length") or 0))
        p = self.path.removeprefix("/v1/api")
        ok = lambda data, status=200: self.out(status, {"success": True, "data": data})
        if p == "/auth/bootstrap": return ok({"user_id": "u1"})
        if p == "/auth/pair/request": return ok({"challenge_id": "c1"})
        if p == "/auth/pair/confirm":
            assert json.loads(body) == {"challenge_id": "c1", "pairing_code": "123456", "auth_scope": "permanent"}
            return ok({"local_secret": "secret", "local_session_id": ""})
        canonical = "|".join((self.command, self.path, h["X-Local-Timestamp"], h["X-Local-Nonce"],
                              "json" if body else "empty", hashlib.sha256(body).hexdigest(), "u1"))
        if h["X-Local-Sig"] != hmac.new(b"secret", canonical.encode(), hashlib.sha256).hexdigest():
            return self.out(401, {"success": False, "code": "INVALID_SIGNATURE", "message": ""})
        if p == "/data/user/slot": return ok({"slot_number": 2})
        if p == "/data/user/device/screen":
            screen.append(json.loads(body))
            return ok({"on": True})
        if self.command == "POST":
            if fail_next and fail_next[0][0] == "http":
                return self.out(409, {"success": False, "message": "", **fail_next.pop(0)[1]})
            turns.append(json.loads(body))
            return ok({"turn_id": "t1", "state": "queued"}, 202)
        if fail_next: return ok({"state": "failed", "error": fail_next.pop(0)[1]})
        ok({"state": "completed", "assistant_text": "echo: " + turns[-1]["input"]["text"]})

    do_GET = do_POST = do_PUT = do


server = HTTPServer(("127.0.0.1", 0), FakeCodie)
threading.Thread(target=server.serve_forever, daemon=True).start()
codie = Codie.at(f" http://127.0.0.1:{server.server_port}/ ")
codie.pair_confirm(codie.pair_request(), "123456")
assert Codie.at("10.0.0.5").cred["url"] == "http://10.0.0.5:8081"

sent = []
bot = Bot(lambda m, **p: sent.append(p["text"]) if m == "sendMessage" else None,
          {"id": 99, "username": "CodieBot"}, codie, {"chats": {}})


def say(text, chat=1, kind="private", **extra):
    sent.clear()
    bot.handle({"message_id": 1, "chat": {"id": chat, "type": kind, **({"first_name": "Ada"} if kind == "private" else {"title": "Friends"})},
                "from": {"id": 5, "first_name": "Ada"}, "text": text, **extra})
    return "".join(sent)


# Authorization
assert "not authorized" in say("hello") and not turns
assert "not authorized" in say("/authorize wröng") and not turns
code = bot.code
assert "Chat authorized" in say(f"/authorize@CodieBot {code}")
assert codie_bot.load_config()["chats"] == {"1": "Ada"}
assert "not authorized" in say(f"/authorize@CodieBot {code}", -7, "group"), "codes are single-use"

# Private
assert say("perché?") == "echo: perché?"
assert (turns[-1]["tools"], turns[-1]["retention"], turns[-1]["slot"]) == ("all", "full", 2)
assert "only understand text messages" in say("")
assert say("x" * 4000) == "echo: " + "x" * 4000 and len(sent) == 2

# Group: replies only when addressed, without tools
say(f"/start@CodieBot {bot.code}", -7, "group")  # sent by the t.me/...?startgroup= link
n = len(turns)
assert say("just us talking", -7, "group") == "" and len(turns) == n
assert say("@codiebot how are you?", -7, "group") == 'echo: [Telegram group "Friends"] Ada: how are you?'
assert (turns[-1]["tools"], turns[-1]["retention"]) == ("none", "chat")
assert "Ada: and then?" in say("and then?", -7, "group", reply_to_message={"from": {"id": 99}})
bot.handle({"chat": {"id": -7, "type": "group"}, "migrate_to_chat_id": -100})
assert codie_bot.load_config()["chats"] == {"1": "Ada", "-100": "Friends"}

# Errors: busy -> retry; screen off -> turned on only from a private chat
fail_next.append(("task", {"code": "DEVICE_BUSY", "retryable": True}))
assert say("are you there?") == "echo: are you there?"
blocked = ("http", {"code": "DEVICE_BLOCKED", "reason": "screen_off"})
fail_next.append(blocked)
assert say("wake up") == "echo: wake up" and screen == [{"on": True}]
fail_next.append(blocked)
assert "screen is off" in say("@CodieBot wake up", -100, "supergroup") and len(screen) == 1

# Revoked chats, and config files from the first version
bot.set_chats(remove="-100")
assert "not authorized" in say("@CodieBot hi", -100, "supergroup")
codie_bot.CONFIG.write_text('{"chats": [1, -7]}')
assert codie_bot.load_config()["chats"] == {"1": "1", "-7": "-7"}

server.shutdown()
server.server_close()
assert "can't reach Codie" in say("hello")
print("OK")
