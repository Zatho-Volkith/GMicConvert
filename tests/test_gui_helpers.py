"""Tests for the GUI's OS helpers (no window is opened)."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

try:
    import tkinter  # noqa: F401
    import gmicconvert_gui as gui
except ImportError:  # tkinter missing (e.g. minimal Linux Python): skip these tests
    gui = None


@unittest.skipIf(gui is None, "tkinter not available")
class GhubProcessTests(unittest.TestCase):
    def test_windows_names(self):
        names = {"explorer.exe", "LGHUB.exe", "lghub_agent.exe", "lghub_updater.exe", "lghub_system_tray.exe"}
        self.assertEqual(gui.ghub_procs(names), ["LGHUB.exe", "lghub_agent.exe", "lghub_system_tray.exe"])

    def test_mac_names(self):
        names = {"Finder", "lghub", "lghub_agent", "lghub_updater", "Dock"}
        self.assertEqual(gui.ghub_procs(names), ["lghub", "lghub_agent"])

    def test_updater_ignored(self):
        self.assertEqual(gui.ghub_procs({"lghub_updater", "lghub_updater.exe"}), [])


if __name__ == "__main__":
    unittest.main()
