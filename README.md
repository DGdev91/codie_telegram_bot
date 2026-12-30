# Codie Telegram Bot

![Codie Telegram Bot](assets/banner.jpg)

Talk to Codie (CODE27) from Telegram, in a private chat or in a group.
Works on Windows, Linux and macOS. The program must run on a computer on the **same network
as Codie** and stay open; you can write from anywhere through Telegram.

## Setup

Open the packaged app, or run it from source with **Python 3.10 or later**:

```sh
python3 -m pip install .    # Windows: py -m pip ...
python3 codie_gui.py        # Windows: py codie_gui.py
```

1. **Telegram**: open **@BotFather**, send `/newbot`, paste the token into the window and press **Connect**.
2. **Codie**: turn on and unlock Codie, press **Find**, then **Pair**, and enter the code shown on its screen.
   If it isn't found, type its IP address.
3. **Chats**: press **Authorize private chat**, then **Start** in Telegram.

Everything is remembered: next time, just open the program.

## Groups

Press **Add to a group** and choose the group in Telegram. If the bot is already in the group,
press **Copy command** and paste the command there. Each code works only once.

Codie replies when the bot is mentioned (`@BotName hello`) or when someone replies to one of
its messages.

| | Private chat | Group |
|---|---|---|
| Codie's tools (lights, alarms, integrations) | yes | no |
| Codie's chat history | yes | yes |
| Long-term memory and diary | yes | no |
| Turns on Codie's screen if it is off | yes | no |

**Warning:** Codie's replies draw on what it remembers about you, so it might mention personal
things in a group. Only authorize groups you trust. Any member of an authorized group can
write to it.

## Languages

The menu at the top right changes the language immediately, both in the window and in the bot's
own messages on Telegram: English (default), German, Spanish, French, Italian, Brazilian Portuguese,
Japanese, Korean and Simplified Chinese. The language Codie itself speaks is set on Codie.

Translations are in `translations.py`; corrections are welcome.

## Without a graphical interface

`python3 codie_bot.py` does the same in a terminal, for example on a home server. It needs
only Python, no other packages. The terminal is in English; the bot's messages use the `language`
set in `config.json` (for example `"it"`). To revoke a chat, stop it and delete the chat from `chats`
in `config.json`.

## Building the packages

PyInstaller can't build for another system, so run each script on its own system. The Windows package
can also be built on Linux with [Wine](https://www.winehq.org/).

| System | Command | Result in `dist/` |
|---|---|---|
| Linux | `./build_linux_mac.sh` | `CodieTelegramBot` |
| macOS | `./build_linux_mac.sh` | `CodieTelegramBot.app` and `CodieTelegramBot-macos.zip` |
| Windows | `build_windows.bat` | `CodieTelegramBot.exe` |
| Windows, from Linux | `./build_windows_wine.sh` | `CodieTelegramBot.exe` |

- `build_windows_wine.sh` needs only Wine and Python 3: it downloads Python for Windows into `build/` and doesn't
  touch your usual Wine setup.
- The Linux package needs a system at least as recent as the one it was built on.
- The packages aren't signed, so Windows and macOS may warn on first launch.
- macOS may ask for permission to access the local network: allow it, then press **Find** again.

The icon and banner sources are `assets/icon.svg` and `assets/banner.svg`; after changing them, export
the other formats again.

### Releases

Publishing a release on GitHub runs the tests, builds the packages for Linux, Windows and macOS (Apple
Silicon and Intel) and attaches them to the release
([`release.yml`](.github/workflows/release.yml)).

## Good to know

- `config.json` contains the bot token and Codie's credentials: don't share it. From source it is
  next to the program. The packaged app keeps it in a `codie-telegram-bot` folder inside `%APPDATA%`
  (Windows), `~/.config` (Linux) or `~/Library/Application Support` (macOS).
- If Codie's IP address changes, pair it again, or better, reserve a fixed IP for it on your router.
- Run only one copy at a time: Telegram doesn't allow two programs to use the same bot.
- On macOS, if `codie_bot.py` reports `CERTIFICATE_VERIFY_FAILED`, install `certifi`
  (`python3 -m pip install certifi`).
- Tests: `python3 test_codie_bot.py`, `python3 test_codie_gui.py` and `python3 test_translations.py`

## License

[MIT](LICENSE)
