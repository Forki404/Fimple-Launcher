from __future__ import annotations

import queue
import threading
import unittest
from unittest import mock

from launcher.ui import main_window as mw


class GameEventQueueTests(unittest.TestCase):
    class Cfg:
        def t(self, key, *args):
            return key

    class LogsPage:
        def __init__(self):
            self.lines = []

        def append_game(self, line):
            self.lines.append((line, threading.get_ident()))

    class Plugins:
        def __init__(self):
            self.events = []

        def instance_payload(self, inst):
            return {"id": inst.id}

        def emit_event(self, name, payload):
            self.events.append((name, payload, threading.get_ident()))

    class Window:
        def __init__(self):
            self._closing = False
            self._game_events = queue.Queue()
            self.pages = {"logs": GameEventQueueTests.LogsPage()}
            self.current_page = "logs"
            self.cfg = GameEventQueueTests.Cfg()
            self.plugins = GameEventQueueTests.Plugins()
            self.running_instance = None
            self.refreshed = []

        def _on_game_log(self, line):
            return mw.MainWindow._on_game_log(self, line)

        def _on_game_exit(self, inst, seconds):
            return mw.MainWindow._on_game_exit(self, inst, seconds)

        def refresh_all(self):
            self.refreshed.append(threading.get_ident())

    class Instance:
        def __init__(self, instance_id):
            self.id = instance_id

    def test_watcher_callbacks_only_enqueue_and_ui_drains_on_main_thread(self):
        main_thread = threading.get_ident()
        win = self.Window()
        inst = self.Instance("fabric-1.21")
        win.running_instance = inst

        worker = threading.Thread(
            target=lambda: (
                mw.MainWindow._queue_game_log(win, "line-1"),
                mw.MainWindow._queue_game_log(win, "line-2"),
                mw.MainWindow._queue_game_exit(win, inst, 12.5),
            ))
        worker.start()
        worker.join(2)

        self.assertEqual(win.pages["logs"].lines, [])
        self.assertEqual(win.plugins.events, [])
        self.assertIs(win.running_instance, inst)

        mw.MainWindow._drain_game_events(win)

        lines = win.pages["logs"].lines
        self.assertEqual([line for line, _ in lines[:2]], ["line-1", "line-2"])
        self.assertEqual(lines[0][1], main_thread)
        self.assertEqual(lines[1][1], main_thread)
        self.assertIn("done", lines[2][0])
        self.assertEqual(lines[2][1], main_thread)
        self.assertIsNone(win.running_instance)
        self.assertEqual(win.plugins.events[0][0], "instance_exited")
        self.assertEqual(win.plugins.events[0][1]["seconds"], 12.5)
        self.assertEqual(win.plugins.events[0][2], main_thread)
        self.assertEqual(win.refreshed, [])

    def test_home_page_logs_and_refresh_happen_on_main_thread(self):
        main_thread = threading.get_ident()
        win = self.Window()
        win.current_page = "home"
        inst = self.Instance("fabric-1.21")
        win.running_instance = inst

        with mock.patch.object(mw.utils, "log") as log_mock:
            worker = threading.Thread(
                target=lambda: (
                    mw.MainWindow._queue_game_log(win, "line-1"),
                    mw.MainWindow._queue_game_exit(win, inst, 1.0),
                ))
            worker.start()
            worker.join(2)
            log_mock.assert_not_called()

            mw.MainWindow._drain_game_events(win)

        log_mock.assert_called_once_with("[MC] line-1", "INFO")
        self.assertEqual(win.refreshed, [main_thread])

    def test_old_instance_exit_does_not_clear_new_running_instance(self):
        win = self.Window()
        old = self.Instance("old")
        new = self.Instance("new")
        win.running_instance = new

        mw.MainWindow._queue_game_exit(win, old, 3.0)
        mw.MainWindow._drain_game_events(win)

        self.assertIs(win.running_instance, new)
        self.assertEqual(win.plugins.events[0][1]["id"], "old")

    def test_closing_window_ignores_queued_game_events(self):
        win = self.Window()
        inst = self.Instance("fabric-1.21")
        mw.MainWindow._queue_game_log(win, "line")
        win._closing = True

        mw.MainWindow._drain_game_events(win)

        self.assertEqual(win.pages["logs"].lines, [])
        self.assertEqual(win.plugins.events, [])


if __name__ == "__main__":
    unittest.main()
