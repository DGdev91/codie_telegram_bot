#!/bin/sh
# Builds the app for the current system (Linux or macOS) in dist/.
set -e
cd "$(dirname "$0")"

python3 -m venv build/venv
build/venv/bin/python -m pip install --quiet --upgrade --upgrade-strategy eager ".[build]"

if [ "$(uname)" = Darwin ]; then mode=--onedir; else mode=--onefile; fi  # macOS .app bundles need onedir
build/venv/bin/python -m PyInstaller --noconfirm --clean --windowed $mode \
    --name CodieTelegramBot --specpath build \
    --icon "$PWD/assets/icon.icns" --add-data "$PWD/assets/icon.png:assets" codie_gui.py

if [ "$(uname)" = Darwin ]; then
    ditto -c -k --keepParent dist/CodieTelegramBot.app dist/CodieTelegramBot-macos.zip
    rm -rf dist/CodieTelegramBot  # intermediate folder, the .app is complete
fi
ls -lh dist
