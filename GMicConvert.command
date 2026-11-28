#!/bin/sh
# Double-click in Finder to start the GMicConvert GUI on macOS.
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 was not found. Install it from https://www.python.org/downloads/ and try again."
    exit 1
fi
if ! python3 -c "import tkinter" >/dev/null 2>&1; then
    echo "Python's tkinter module is missing."
    echo "The python.org installer includes it. With Homebrew: brew install python-tk"
    exit 1
fi
nohup python3 -I gmicconvert_gui.py "$@" >/dev/null 2>&1 &
exit 0
