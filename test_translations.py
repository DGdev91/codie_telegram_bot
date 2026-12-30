"""Check that every text shown to the user is translated in every language, with the same placeholders."""
import ast
import re
from pathlib import Path

import codie_bot
from translations import _LISTS, KEYS, LANGUAGES, set_language, tr

assert set(_LISTS) == set(LANGUAGES) - {"en"} and len(set(KEYS)) == len(KEYS)
fields = lambda s: sorted(re.findall(r"{\w+}", s))
for code, texts in _LISTS.items():
    assert len(texts) == len(KEYS), (code, len(texts), len(KEYS))
    for key, text in zip(KEYS, texts):
        assert text and fields(key) == fields(text), (code, key, text)

# Texts passed to tr() and show_text() in the code, including "a" if x else "b"
used = set(codie_bot.ERRORS.values())
for name in ("codie_bot.py", "codie_gui.py"):
    for node in ast.walk(ast.parse(Path(__file__).with_name(name).read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call):
            func = getattr(node.func, "id", getattr(node.func, "attr", ""))
            if func in ("tr", "show_text"):
                arg = node.args[func == "show_text"]
                for part in (arg.body, arg.orelse) if isinstance(arg, ast.IfExp) else (arg,):
                    if isinstance(part, ast.Constant):
                        used.add(part.value)
assert used == set(KEYS), used ^ set(KEYS)

set_language("xx")
assert tr("Pair") == "Pair", "unknown languages fall back to English"
print("OK")
