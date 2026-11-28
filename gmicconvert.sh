#!/bin/sh
# Starts the GMicConvert GUI on Linux (and other Unix systems).
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 was not found. Install it with your package manager and try again."
    exit 1
fi
if ! python3 -c "import tkinter" >/dev/null 2>&1; then
    echo "Python's tkinter module is missing. Install it, for example:"
    echo "  Fedora:        sudo dnf install python3-tkinter"
    echo "  Debian/Ubuntu: sudo apt install python3-tk"
    echo "  Arch:          sudo pacman -S tk"
    echo "On an immutable distro (Bazzite, Silverblue), run this inside a distrobox/toolbox instead."
    exit 1
fi
exec python3 -I gmicconvert_gui.py "$@"
