from __future__ import annotations

import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from launcher import config as config_mod
from launcher import instances as instmod, paths
from launcher.config import get_config


class FakeWindow:
    def __init__(self):
        self.cancelled = 0

    def selected_instance(self):
        return None

    def launch_selected(self):
        pass

    def start_install(self, loader):
        pass

    def cancel_current(self):
        self.cancelled += 1


class HomePageProgressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        (root / "instances").mkdir()
        self._patchers = [
            mock.patch.object(paths, "data_dir", return_value=root),
            mock.patch.object(paths, "instances_dir", return_value=root / "instances"),
        ]
        for p in self._patchers:
            p.start()
        self.addCleanup(self._cleanup, root)
        config_mod._CONFIG = None
        self.cfg = get_config()
        self.cfg.set("language", "ru")
        from launcher.ui.pages.home import HomePage

        self.home = HomePage(FakeWindow())
        self.row = self.home.progress

    def _cleanup(self, root):
        for p in reversed(self._patchers):
            p.stop()
        config_mod._CONFIG = None
        instmod._REPO = None
        self._tmp.cleanup()

    def test_status_preserves_determinate_progress(self):
        home, row = self.home, self.row
        home.show_progress("Установка Minecraft…")
        self.assertFalse(row.isHidden())
        self.assertEqual(row.status.text(), "Установка Minecraft…")
        self.assertEqual((row.bar.minimum(), row.bar.maximum()), (0, 0))
        self.assertEqual(row.pct.text(), "")

        home.set_progress(35, 100, 35)
        self.assertEqual((row.bar.minimum(), row.bar.maximum()), (0, 100))
        self.assertEqual(row.bar.value(), 35)
        self.assertEqual(row.pct.text(), "35%")

        home.set_status("Download Assets")
        self.assertEqual(row.status.text(), "Установка Minecraft… · Download Assets")
        self.assertEqual((row.bar.minimum(), row.bar.maximum()), (0, 100))
        self.assertEqual(row.bar.value(), 35)
        self.assertEqual(row.pct.text(), "35%")

    def test_generic_stage_matching_task_is_suppressed(self):
        home, row = self.home, self.row
        home.show_progress("Установка Fabric…")
        home.set_status("Установка…")
        self.assertEqual(row.status.text(), "Установка Fabric…")
        home.set_status("Running installer")
        self.assertEqual(row.status.text(), "Установка Fabric… · Running installer")

    def test_byte_progress_unknown_total_and_clamping(self):
        home, row = self.home, self.row
        home.show_progress("Загрузка")
        home.set_progress(512 * 1024, 2 * 1024 * 1024, 25)
        self.assertIn("512", row.status.text())
        self.assertEqual(row.bar.value(), 25)
        self.assertEqual(row.pct.text(), "25%")

        home.set_progress(1024, 0, 0)
        self.assertEqual((row.bar.minimum(), row.bar.maximum()), (0, 0))
        self.assertIn("1", row.status.text())

        home.set_progress(1, 10, 250)
        self.assertEqual(row.bar.value(), 100)
        self.assertEqual(row.pct.text(), "100%")
        home.set_progress(1, 10, -5)
        self.assertEqual(row.bar.value(), 0)
        self.assertEqual(row.pct.text(), "0%")

    def test_hide_resets_state(self):
        home, row = self.home, self.row
        home.show_progress("Загрузка")
        home.set_status("Downloading")
        home.set_progress(1, 2, 50)
        home.hide_progress()
        self.assertTrue(row.isHidden())
        self.assertEqual(home._status_text, "")
        self.assertEqual(home._stage_text, "")
        self.assertEqual(home._progress_detail, "")

    def test_cancel_button_is_sized_and_uses_icon(self):
        self.home.show_progress("Загрузка")
        btn = self.row.cancel_btn
        self.assertFalse(btn.isHidden())
        self.assertGreaterEqual(btn.width(), 26)
        self.assertGreaterEqual(btn.height(), 26)
        self.assertFalse(btn.icon().isNull())
        self.assertGreaterEqual(btn.iconSize().width(), 12)
        self.assertTrue(bool(btn.toolTip()))

    def test_cancel_button_delegates_to_home_window(self):
        self.home.show_progress("Загрузка")
        self.row.cancel_btn.click()
        self.assertEqual(self.home.w.cancelled, 1)

    def test_cancel_button_finds_ancestor_handler(self):
        from PySide6.QtWidgets import QWidget

        from launcher.ui.widgets import ProgressRow

        calls = []

        class Host(QWidget):
            def cancel_current(self):
                calls.append("cancel")

        host = Host()
        inner = QWidget(host)
        row = ProgressRow(inner)
        row.set("Загрузка", 10)
        row.cancel_btn.click()
        self.assertEqual(calls, ["cancel"])

    def test_mainwindow_cancel_sets_cancelling_state_and_finishes_hidden(self):
        from launcher.ui import main_window as mw
        from launcher.ui.widgets import ProgressRow

        cfg = self.cfg

        class Worker:
            def __init__(self):
                self.interrupted = False

            def requestInterruption(self):
                self.interrupted = True

            def isInterruptionRequested(self):
                return self.interrupted

        class Home:
            def __init__(self):
                self.progress = ProgressRow()
                self.calls = []

            def hide_progress(self):
                self.calls.append("hide")

        class Stub:
            def __init__(self):
                self.cfg = cfg
                self.worker = Worker()
                self.pages = {"home": Home()}
                self._home_cancel_requested = False
                self._home_cancel_locked = False

        stub = Stub()
        mw.MainWindow.cancel_current(stub)
        self.assertTrue(stub.worker.interrupted)
        self.assertTrue(stub._home_cancel_requested)
        row = stub.pages["home"].progress
        self.assertTrue(row._cancelling)
        self.assertEqual(row.status.text(), cfg.t("fimple_cancelling"))
        self.assertFalse(row.cancel_btn.isEnabled())
        row.set("ignored", 50)
        self.assertEqual(row.status.text(), cfg.t("fimple_cancelling"))
        mw.MainWindow._on_home_worker_finished(stub, stub.worker)
        self.assertIsNone(stub.worker)
        self.assertFalse(stub._home_cancel_requested)
        self.assertEqual(stub.pages["home"].calls, ["hide"])
        row.reset()
        self.assertFalse(row._cancelling)
        self.assertTrue(row.cancel_btn.isEnabled())

    def test_update_extraction_disables_cancel(self):
        from launcher.ui import main_window as mw

        cfg = self.cfg
        home = self.home
        home.show_progress("Установка версии…")

        class Stub:
            def __init__(self):
                self.cfg = cfg
                self.pages = {"home": home}
                self._home_cancel_locked = False

            def _home_status(self, text):
                home.set_status(text)

        stub = Stub()
        mw.MainWindow._version_change_status(stub, cfg.t("update_extracting"))
        self.assertTrue(stub._home_cancel_locked)
        self.assertFalse(home.progress.cancel_btn.isEnabled())
        self.assertIn(cfg.t("update_extracting"),
                      home.progress.status.text())


class MllProgressTests(unittest.TestCase):
    def test_set_max_zero_single_item_and_reset(self):
        events = []
        cb = instmod._MllProgress(
            lambda d, t, p: events.append((d, t, p)), None, None)
        cb.set_max(0)
        cb.set_progress(1)
        self.assertEqual(events, [(100, 100, 100)])

        events.clear()
        cb.set_max(3)
        cb.set_progress(3)
        self.assertEqual(events, [(100, 100, 100)])

        events.clear()
        cb.set_status("Download Libraries")
        self.assertEqual(events, [])

    def test_file_statuses_are_generalized(self):
        statuses = []
        logs = []
        cb = instmod._MllProgress(None, statuses.append, logs.append)
        cb.set_status("Download Libraries")
        cb.set_status("Download fabric-installer.jar")
        cb.set_status("Download 1.20.1.json")
        cb.set_status("Running processor foo.jar")
        cb.set_status("Extract overrides")
        cb.set_status("Extract foo.jar]")
        self.assertEqual(statuses, [
            "Download Libraries",
            "Running processor",
            "Extract overrides",
            "Extracting",
        ])
        self.assertIn("Download fabric-installer.jar", logs)
        self.assertIn("Download 1.20.1.json", logs)


class MainWindowProgressWiringTests(unittest.TestCase):
    class Cfg:
        def t(self, key, *args):
            return f"{key}:" + ",".join(str(a) for a in args) if args else key

        def set(self, *_args):
            pass

        def save(self):
            pass

    class Home:
        def __init__(self):
            self.calls = []

        def show_progress(self, text="", percent=-1):
            self.calls.append(("show", text, percent))

        def set_status(self, text=""):
            self.calls.append(("status", text))

        def set_progress(self, downloaded, total, percent):
            self.calls.append(("progress", downloaded, total, percent))

        def hide_progress(self):
            self.calls.append(("hide",))

    class WindowStub:
        def __init__(self, home):
            self.cfg = MainWindowProgressWiringTests.Cfg()
            self.pages = {"home": home}
            self.current_page = "home"
            self.worker = None
            self._version_target = None
            self._install_done = lambda *a: None
            self._install_error = lambda *a: None
            self._mod_done = lambda *a: None
            self._version_change_done = lambda *a: None
            self._version_change_error = lambda *a: None

        def switch_page(self, *_args, **_kwargs):
            pass

        def refresh_all(self):
            pass

    def test_run_install_wires_progress_and_status(self):
        from launcher.ui import main_window as mw

        captured = {}

        def fake_background(_fn, **kwargs):
            captured.update(kwargs)
            return object()

        home = self.Home()
        stub = self.WindowStub(home)
        stub._home_progress = mw.MainWindow._home_progress.__get__(stub)
        stub._home_status = mw.MainWindow._home_status.__get__(stub)
        with mock.patch.object(mw, "background", new=fake_background):
            mw.MainWindow._run_install(stub, "fabric", "1.21.1", "0.16.5")
        self.assertIs(captured["on_progress"], stub._home_progress)
        self.assertIs(captured["on_status"], stub._home_status)
        captured["on_status"]("Running installer")
        captured["on_progress"](25, 100, 25)
        self.assertIn(("status", "Running installer"), home.calls)
        self.assertIn(("progress", 25, 100, 25), home.calls)

    def test_install_error_hides_progress(self):
        from launcher.ui import main_window as mw

        home = self.Home()
        stub = self.WindowStub(home)
        with mock.patch.object(mw.dialogs, "error", new=lambda *a, **k: None):
            mw.MainWindow._install_error.__get__(stub)("boom")
        self.assertEqual(home.calls, [("hide",)])

    def test_install_error_suppressed_when_cancelled(self):
        from launcher.ui import main_window as mw

        home = self.Home()
        stub = self.WindowStub(home)
        stub._home_cancel_requested = True
        with mock.patch.object(mw.dialogs, "error",
                               side_effect=AssertionError("dialog shown")):
            mw.MainWindow._install_error.__get__(stub)("Операция отменена")
        self.assertEqual(home.calls, [("hide",)])


class CancelIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_worker_lock_cancel_ignores_interruption_for_result(self):
        from launcher.workers import Worker

        started = threading.Event()
        release = threading.Event()
        results = []

        def work(ctx):
            started.set()
            release.wait(2)
            return "done"

        worker = Worker(work)
        worker.result.connect(results.append)
        worker.start()
        self.assertTrue(started.wait(2))
        worker.requestInterruption()
        self.assertTrue(worker.ctx.is_cancelled)
        worker.ctx.lock_cancel()
        self.assertFalse(worker.ctx.is_cancelled)
        release.set()
        self.assertTrue(worker.wait(2000))
        self.app.processEvents()
        self.assertEqual(results, ["done"])

    def test_download_release_cancellation_cleans_partial_file(self):
        from launcher import updater
        from launcher.updater import Release

        class Response:
            headers = {"Content-Type": "application/zip", "Content-Length": "6"}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def raise_for_status(self):
                pass

            def iter_content(self, _size):
                yield b"abc"
                yield b"def"

        checks = []

        def cancelled():
            checks.append(1)
            return len(checks) >= 2

        release = Release(
            tag="15.0.0", name="15.0.0", body="", url="",
            assets=[{"name": "update.zip", "url": "https://api.github.com/a",
                     "browser_download_url": "", "size": 6}])
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(paths, "temp_dir", return_value=Path(td)), \
                 mock.patch("requests.get", return_value=Response()):
                with self.assertRaisesRegex(RuntimeError, "отмен"):
                    updater.download_release(release, cancelled=cancelled)
            self.assertFalse((Path(td) / "update.zip").exists())


if __name__ == "__main__":
    unittest.main()
