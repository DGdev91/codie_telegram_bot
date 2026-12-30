#!/bin/sh
# Builds dist/CodieTelegramBot.exe on Linux: runs build_windows.bat in Wine, with its own Wine prefix in build/.
set -e
cd "$(dirname "$0")"
command -v wine >/dev/null || { echo "Install Wine first." >&2; exit 1; }

version=3.13.17
python=build/python-$version
if [ ! -f "$python/tools/python.exe" ]; then
    mkdir -p build
    curl -fL -o build/python.zip "https://api.nuget.org/v3-flatcontainer/python/$version/python.$version.nupkg"
    python3 -m zipfile -e build/python.zip "$python"
fi

export WINEPREFIX="$PWD/build/wine" WINEDEBUG=-all WINEDLLOVERRIDES="mscoree,mshtml="  # no Mono/Gecko prompts
export PYTHON="build\\python-$version\\tools\\python.exe"
rm -f dist/CodieTelegramBot.exe
wine cmd /c build_windows.bat
test -f dist/CodieTelegramBot.exe
