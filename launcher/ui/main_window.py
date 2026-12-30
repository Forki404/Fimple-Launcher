from __future__ import annotations

import queue
import time
from typing import Dict, List, Optional

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFrame, QHBoxLayout, QLabel,
                               QMainWindow, QMenu, QMessageBox, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import accounts as accmod
from .. import appicon
from .. import instances as instmod
from .. import java as javamod
from .. import paths, utils
from ..config import get_config
from ..plugins import PluginManager
from ..workers import background, is_alive
from . import dialogs, icons, shortcuts, theme
from .pages import (ContentPage, HomePage, InstancesPage, JavaPage, LogsPage,
                    SettingsPage)
from .widgets import (Avatar, Badge, Card, ElidedLabel, FlatCard, GhostButton,
                      IconButton, InstanceIcon, PrimaryButton, divider, label,
                      round_pixmap, spacer, toast)

NAV = [
    ("home", "home", "nav_home"),
    ("instances", "cube", "nav_instances"),
    ("mods", "library", "nav_mods"),
    ("java", "coffee", "nav_java"),
    ("logs", "terminal", "nav_logs"),
    ("settings", "gear", "nav_settings"),
]


class NavButton(QFrame):
    def __init__(self, key: str, glyph: str, text: str, parent=None):
        super().__init__(parent)
        self.key = key
        self.setObjectName("NavItem")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(42)
        self._radius = 0 if theme.is_minecraft() else 10
        self.setStyleSheet(
            f"#NavItem{{background:transparent;border-radius:{self._radius}px;}}"
            f"#NavItem:hover{{background:{theme.CARD_HOVER};}}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(11, 0, 11, 0)
        lay.setSpacing(11)
        self.icon = QLabel()
        self.icon.setPixmap(icons.make_pixmap(glyph, theme.TEXT_DIM, 18))
        self.icon.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay.addWidget(self.icon)
        self.text = label(text, size=13, bold=False, color=theme.TEXT_DIM)
        self.text.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay.addWidget(self.text, 1)
        self._text = text
        self.active = False

    def set_active(self, active: bool) -> None:
        self.active = active
        accent_name = get_config().get("accent", "blue")
        color = theme.accent_ink(accent_name) if active else theme.TEXT_DIM
        self.icon.setPixmap(icons.make_pixmap(NAV_GLYPHS.get(self.key, "cube"), color, 18))
        self.text.setText(self._text)
        self.text.setFont(theme.ui_font(13, 700 if active else 400))
        self.text.setStyleSheet(
            f"color:{color};background:transparent;"
            f"font-weight:{'700' if active else '400'};font-size:13px;")
        if active:
            bg = theme.accent_soft(accent_name, 46)
            hover = theme.accent_soft(accent_name, 70)
        else:
            bg = "transparent"
            hover = theme.CARD_HOVER
        radius = 0 if theme.is_minecraft() else 10
        if theme.is_minecraft():
            border = (f"border:2px solid {theme.accent(accent_name)};"
                      if active else "border:2px solid transparent;")
            self.setStyleSheet(
                f"#NavItem{{background:{bg};{border}border-radius:0px;}}"
                f"#NavItem:hover{{background:{hover};}}")
        else:
            self.setStyleSheet(
                f"#NavItem{{background:{bg};border-radius:{radius}px;}}"
                f"#NavItem:hover{{background:{hover};}}")


NAV_GLYPHS = {k: g for k, g, _ in NAV}


def _cancel_requested(window) -> bool:
    worker = getattr(window, "worker", None)
    if getattr(worker, "_cancel_locked", False):
        return False
    if getattr(window, "_home_cancel_requested", False):
        return True
    if worker is None:
        return False
    try:
        return bool(worker.isInterruptionRequested())
    except (RuntimeError, AttributeError):
        return False


class VersionLabel(QLabel):
    clicked = Signal()

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setFont(theme.ui_font(10))
        self.setStyleSheet(f"color:{theme.TEXT_MUTED};background:transparent;")
        self.setAlignment(Qt.AlignCenter)
        self.setCursor(Qt.PointingHandCursor)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()
            e.accept()
            return
        super().mouseReleaseEvent(e)


class MainWindow(QMainWindow):
    def __init__(self, check_updates_on_start: bool = True):
        super().__init__()
        self.cfg = get_config()
        self._check_updates_on_start = check_updates_on_start
        self.pages: Dict[str, QWidget] = {}
        self.nav_buttons: Dict[str, NavButton] = {}
        self.current_page = "home"
        self.selected_id: Optional[str] = None
        self.running_instance: Optional[instmod.Instance] = None
        self.worker = None
        self._home_cancel_requested = False
        self._home_cancel_locked = False
        self.update_info = None
        self._pending_instance = None
        self._java_scan = None
        self._java_scan_generation = -1
        self._avatar_worker = None
        self._avatar_attempted: set[str] = set()
        self._closing = False
        self._game_events: queue.Queue = queue.Queue()
        self._game_timer = QTimer(self)
        self._game_timer.setInterval(40)
        self._game_timer.timeout.connect(self._drain_game_events)
        self._version_menu = None
        self._releases_worker = None
        self._releases_cache = None
        self._releases_token = 0
        self._version_target = None
        self.plugins = PluginManager(self)

        insts = instmod.repo().all()
        if insts:
            self.selected_id = insts[0].id

        self.setWindowTitle(self.cfg.t("app_title"))
        self.resize(self.cfg.get("window_width") or 1180,
                    self.cfg.get("window_height") or 760)
        self.setMinimumSize(QSize(980, 640))
        self.setWindowIcon(appicon.app_icon(theme.accent(self.cfg.get("accent"))))

        self._apply_app_theme()
        self._build()
        self.apply_theme()
        self.switch_page("home")
        self._build_shortcuts()
        self.plugins.load_enabled()
        self._refresh_account_badge()

        QTimer.singleShot(0, lambda: self.plugins.emit_event(
            "launcher_ready", {"version": paths.app_version()}))
        QTimer.singleShot(0, self._ensure_java_scan)
        QTimer.singleShot(400, self._post_start)
        QTimer.singleShot(1500, self._ticker)

    def _build(self):
        central = QWidget()
        central.setObjectName("Root")
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(232)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(14, 18, 14, 14)
        sl.setSpacing(6)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        self.brand_logo = QLabel()
        self.brand_logo.setPixmap(appicon.app_pixmap(32, theme.accent(self.cfg.get("accent"))))
        brand.addWidget(self.brand_logo)
        self.brand_text = label("Fimple Launcher", size=17, bold=True)
        self.brand_text.setStyleSheet(
            f"color:{theme.TEXT};background:transparent;font-weight:700;font-size:17px;")
        brand.addWidget(self.brand_text)
        brand.addStretch(1)
        sl.addLayout(brand)
        sl.addSpacing(14)

        for key, glyph, text_key in NAV:
            btn = NavButton(key, glyph, self.cfg.t(text_key))
            btn.mouseReleaseEvent = self._nav_event(btn)
            self.nav_buttons[key] = btn
            sl.addWidget(btn)

        sl.addStretch(1)
        sl.addWidget(divider())

        self.account_btn = QFrame()
        self.account_btn.setObjectName("AccountCard")
        self.account_btn.setStyleSheet(
            f"#AccountCard{{background:{theme.CARD};"
            f"border:1px solid {theme.BORDER};border-radius:12px;}}")
        al = QHBoxLayout(self.account_btn)
        al.setContentsMargins(10, 9, 10, 9)
        al.setSpacing(9)
        self.account_avatar = Avatar(30)
        al.addWidget(self.account_avatar)
        abox = QVBoxLayout()
        abox.setSpacing(1)
        self.account_name = ElidedLabel("", size=12, bold=True)
        self.account_type = ElidedLabel("", size=10, color=theme.TEXT_MUTED)
        abox.addWidget(self.account_name)
        abox.addWidget(self.account_type)
        al.addLayout(abox, 1)
        self.account_settings_btn = IconButton("sliders", theme.TEXT_MUTED, 26,
                                               tip=self.cfg.t("accounts"))
        self.account_settings_btn.clicked.connect(self.open_account_settings)
        al.addWidget(self.account_settings_btn)
        sl.addWidget(self.account_btn)

        self.version_label = VersionLabel(f"v{paths.app_version()}")
        self.version_label.setToolTip(self.cfg.t("version_menu_hint"))
        self.version_label.clicked.connect(self.open_version_menu)
        sl.addWidget(self.version_label)
        root.addWidget(side)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        self.pages["home"] = HomePage(self)
        self.pages["instances"] = InstancesPage(self)
        self.pages["mods"] = ContentPage(self)
        self.pages["java"] = JavaPage(self)
        self.pages["logs"] = LogsPage(self)
        self.pages["settings"] = SettingsPage(self)
        for key in NAV:
            k = key[0]
            self.stack.addWidget(self.pages[k])

        self.pages["home"].request_page.connect(self.switch_page)

    def _nav_event(self, btn: NavButton):
        def handler(event):
            self.switch_page(btn.key)
            if btn.key != "home":
                event.accept()
        return handler

    def open_account_settings(self):
        self.switch_page("settings")
        page = self.pages.get("settings")
        if hasattr(page, "show_accounts"):
            page.show_accounts()

    @property
    def workers(self):
        from .. import workers as workers_mod

        return workers_mod

    def _build_shortcuts(self):
        for i, key in enumerate(shortcuts.NAV_PAGES, start=1):
            sc = QShortcut(QKeySequence(f"Ctrl+{i}"), self)
            sc.activated.connect(lambda k=key: self.switch_page(k))
        actions = {
            "hotkey_launch": self.launch_selected,
            "hotkey_refresh": self.refresh_all,
            "hotkey_quit": self.close,
        }
        for keys, label in shortcuts.ACTION_KEYS:
            slot = actions.get(label)
            if slot is not None:
                QShortcut(QKeySequence(keys), self).activated.connect(slot)
        QShortcut(QKeySequence("F5"), self).activated.connect(self.refresh_all)

    def _restyle_chrome(self):
        self.brand_text.setFont(theme.ui_font(17, 700))
        self.brand_text.setStyleSheet(
            f"color:{theme.TEXT};background:transparent;font-weight:700;font-size:17px;")
        if theme.is_minecraft():
            self.account_btn.setStyleSheet(
                f"#AccountCard{{background:{theme.CARD};"
                f"border:2px solid {theme.SHADOW};"
                f"border-top-color:{theme.HILITE};"
                f"border-left-color:{theme.HILITE};"
                f"border-radius:{theme.RADIUS_CONTROL}px;}}")
        else:
            self.account_btn.setStyleSheet(
                f"#AccountCard{{background:{theme.CARD};"
                f"border:1px solid {theme.BORDER};"
                f"border-radius:{theme.RADIUS_CONTROL}px;}}")
        self.account_name.setFont(theme.ui_font(12, 700))
        self.account_type.setFont(theme.ui_font(10))
        self.account_type.setStyleSheet(f"color:{theme.TEXT_MUTED};background:transparent;")
        self.version_label.setFont(theme.ui_font(10))
        self.version_label.setStyleSheet(f"color:{theme.TEXT_MUTED};background:transparent;")
        self.account_settings_btn.set_color(theme.TEXT_MUTED)
        self.account_settings_btn.setStyleSheet(
            "QPushButton{background:transparent;border:none;}"
            f"QPushButton:hover{{background:{theme.CARD_HOVER};"
            f"border-radius:{theme.RADIUS_BADGE}px;}}")

    def _apply_app_theme(self) -> str:
        from PySide6.QtWidgets import QApplication

        accent = self.cfg.get("accent")
        theme.set_theme(self.cfg.get("theme", theme.THEME_FIMPLE))
        css = theme.stylesheet(accent)
        self.setStyleSheet(css)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(css)
            theme.apply_app_font(app)
            app.setWindowIcon(appicon.app_icon(theme.accent(accent)))
        return css

    def apply_theme(self, rebuild: bool = False):
        self._apply_app_theme()
        if rebuild:
            self.rebuild_pages()
        accent = self.cfg.get("accent")
        self._restyle_chrome()
        self.brand_logo.setPixmap(appicon.app_pixmap(32, theme.accent(accent)))
        for key, btn in self.nav_buttons.items():
            btn.set_active(btn.key == self.current_page)
        self.version_label.setText(f"v{paths.app_version()}")
        self.setWindowIcon(appicon.app_icon(theme.accent(accent)))
        for widget in self.findChildren(QWidget):
            refresh = getattr(widget, "refresh_accent", None)
            if callable(refresh):
                try:
                    refresh()
                except Exception as exc:
                    utils.log(f"Обновление акцента {type(widget).__name__}: {exc}", "WARN")

    def rebuild_pages(self):
        old = self.stack
        new_stack = QStackedWidget()
        for key, _g, _t in NAV:
            self.pages[key].deleteLater()
            self.pages[key] = self._make_page(key)
            new_stack.addWidget(self.pages[key])
        self.stack = new_stack
        root_layout = old.parentWidget().layout()
        idx = root_layout.indexOf(old)
        if idx < 0:
            idx = root_layout.count()
        root_layout.removeWidget(old)
        root_layout.insertWidget(idx, new_stack)
        old.hide()
        old.deleteLater()
        self.pages["home"].request_page.connect(self.switch_page)
        self.switch_page(self.current_page, force=True)
        self.refresh_all()
        self.plugins.rebind_ui()

    def retranslate(self):
        self.cfg = get_config()
        theme.install_qt_translator(self.cfg.lang)
        self.setWindowTitle(self.cfg.t("app_title"))
        self.version_label.setToolTip(self.cfg.t("version_menu_hint"))
        if self._version_menu is not None:
            try:
                self._version_menu.close()
            except Exception:
                pass
        for key, btn in self.nav_buttons.items():
            text_key = next(t for k, _g, t in NAV if k == key)
            btn._text = self.cfg.t(text_key)
            btn.text.setText(btn._text)
            btn.set_active(key == self.current_page)
        self.apply_theme(rebuild=True)

    def _make_page(self, key: str) -> QWidget:
        if key == "home":
            return HomePage(self)
        if key == "instances":
            return InstancesPage(self)
        if key == "mods":
            inst = self.selected_instance()
            return ContentPage(self, inst)
        if key == "java":
            return JavaPage(self)
        if key == "logs":
            return LogsPage(self)
        return SettingsPage(self)

    def switch_page(self, key: str, force: bool = False):
        if key not in self.pages:
            return
        if self.current_page == key and not force:
            return
        self.current_page = key
        idx = [k[0] for k in NAV].index(key)
        self.stack.setCurrentIndex(idx)
        for k, btn in self.nav_buttons.items():
            btn.set_active(k == key)
        page = self.pages[key]
        if hasattr(page, "refresh"):
            page.refresh()
        if key == "mods":
            page.set_instance(self.selected_instance())
        if hasattr(page, "on_shown"):
            page.on_shown()
        if hasattr(self, "plugins"):
            self.plugins.emit_event("page_changed", {"page": key})

    def current_id(self) -> Optional[str]:
        return self.selected_id

    def selected_instance(self) -> Optional[instmod.Instance]:
        if not self.selected_id:
            return None
        return instmod.repo().get(self.selected_id)

    def select_instance(self, instance_id: Optional[str]):
        self.selected_id = instance_id
        self.refresh_all()

    def _refresh_account_badge(self, fetch_missing: bool = True):
        acc = accmod.store()
        cur = acc.current()
        if cur is None:
            name = self.cfg.mask_text(self.cfg.get("nickname") or "Player")
            self.account_name.setText(name)
            self.account_type.setText(self.cfg.t("account_offline"))
            self.account_avatar.set_name(name)
            self.account_avatar.set_image(None)
            return
        name = self.cfg.mask_text(cur.username)
        self.account_name.setText(name)
        self.account_type.setText("Ely.by" if cur.type == "ely"
                                  else self.cfg.t("account_offline"))
        self.account_avatar.set_name(name)
        path = acc.avatar_path(cur)
        self.account_avatar.set_image(path)
        if fetch_missing:
            self._fetch_avatars()

    def _fetch_avatars(self):
        if is_alive(self._avatar_worker) or self._closing:
            return
        store = accmod.store()
        missing = [a for a in store.all()
                   if a.type == "ely" and store.avatar_path(a) is None
                   and a.id not in self._avatar_attempted]
        if not missing:
            return
        for a in missing:
            self._avatar_attempted.add(a.id)

        def work():
            st = accmod.store()
            for account in missing:
                st.fetch_avatar(account)
            return True

        self._avatar_worker = background(
            work, on_result=lambda _r: self._avatars_loaded(),
            on_error=lambda e: utils.log(f"Аватары Ely.by: {e}", "WARN"),
            on_finish=self._avatars_finished, parent=self)

    def _avatars_loaded(self):
        if self._closing:
            return
        self._refresh_account_badge(fetch_missing=False)
        page = self.pages.get("settings")
        if page is not None and hasattr(page, "_render_accounts"):
            page._render_accounts()

    def _avatars_finished(self):
        self._avatar_worker = None

    def refresh_all(self):
        instmod.repo().invalidate()
        self._refresh_account_badge()
        for key, page in self.pages.items():
            if key in ("home", "instances") and hasattr(page, "refresh"):
                try:
                    page.refresh()
                except Exception as e:
                    utils.log(f"refresh({key}): {e}", "WARN")

    def pick_install_loader(self):
        m = QMenu(self)
        for loader, glyph in instmod.LOADER_ORDER:
            name = self.cfg.t(f"install_{loader}")
            if not instmod.loader_enabled(loader):
                act = m.addAction(icons.make_icon(glyph, theme.TEXT_MUTED, 16),
                                  f"{name} · {self.cfg.t('coming_soon')}")
                act.setEnabled(False)
                act.setToolTip(self.cfg.t("loader_soon_hint"))
                continue
            m.addAction(icons.make_icon(glyph,
                                        instmod.LOADER_COLORS.get(loader, theme.TEXT_DIM), 16),
                        name, lambda _=False, ld=loader: self.start_install(ld))
        m.exec(self.cursor().pos())

    def start_install(self, loader: str):
        if not instmod.loader_enabled(loader):
            dialogs.info(self,
                         f"{self.cfg.t(f'install_{loader}')}: "
                         f"{self.cfg.t('loader_soon_hint')}",
                         self.cfg.t("install"))
            return
        dlg = dialogs.InstallDialog(loader, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        mc, lv = dlg.chosen_mc, dlg.chosen_loader
        if not mc:
            return
        if instmod.version_installed(mc):
            self.cfg.set("last_version", mc)
            self.cfg.save()
        self._run_install(loader, mc, lv)

    def _run_install(self, loader: str, mc: str, loader_version: str):
        installer, _arg = instmod.INSTALLERS.get(loader, (None, ""))
        if installer is None:
            self.pages["home"].hide_progress()
            dialogs.error(self,
                          f"{self.cfg.t(f'install_{loader}')}: "
                          f"{self.cfg.t('loader_soon_hint')}",
                          self.cfg.t("error"))
            return
        home = self.pages["home"]
        if self.current_page != "home":
            self.switch_page("home", force=True)
        home.show_progress(f"{self.cfg.t('installing_short')} {self.cfg.t('install_' + loader)}…")
        self.cfg.set("last_version", mc)
        self.cfg.set("last_loader_version", loader_version)
        self.cfg.save()
        self._home_cancel_requested = False
        self._home_cancel_locked = False

        def work(ctx):
            def on_progress(downloaded: int, total: int, percent: int) -> None:
                ctx.check_cancelled()
                ctx.progress(downloaded, total, percent)

            def on_status(text: str) -> None:
                ctx.check_cancelled()
                ctx.status(text)

            result = installer(mc, loader_version, on_progress, on_status, ctx.log)
            ctx.check_cancelled()
            return result

        worker = None

        def on_finish():
            if worker is not None:
                self._on_home_worker_finished(worker)

        worker = background(
            work, on_result=lambda version_id: self._install_done(loader, mc, version_id),
            on_error=self._install_error, parent=self,
            on_progress=self._home_progress, on_status=self._home_status,
            on_finish=on_finish)
        self.worker = worker

    def _install_done(self, loader: str, mc: str, version_id: str):
        cfg = get_config()
        base = instmod.build_instance_id(mc, loader,
                                         version_id if loader in ("forge", "neoforge",
                                                                  "optifine") else "")
        inst_id = base
        n = 1
        while instmod.repo().get(inst_id) is not None:
            inst_id = f"{base}-{n}"
            n += 1
        inst = instmod.repo().create(inst_id, version_id, loader)
        self.selected_id = inst.id
        home = self.pages["home"]
        home.progress.set_done(cfg.t("installed_ok", cfg.t(f"install_{loader}")))
        QTimer.singleShot(1800, home.hide_progress)
        self.refresh_all()
        self.switch_page("home", force=True)
        toast(self, f"{cfg.t('installed_ok', inst.id)}", "success")
        if cfg.get("auto_play"):
            QTimer.singleShot(700, lambda: self.launch_instance(inst))

    def _home_progress(self, downloaded: int, total: int, percent: int):
        home = self.pages.get("home")
        if home is not None:
            home.set_progress(downloaded, total, percent)

    def _home_status(self, text: str):
        home = self.pages.get("home")
        if home is not None:
            home.set_status(text)

    def _on_home_worker_finished(self, worker):
        if getattr(self, "worker", None) is not worker:
            return
        cancelled = _cancel_requested(self)
        self.worker = None
        self._home_cancel_requested = False
        self._home_cancel_locked = False
        if not cancelled:
            return
        home = self.pages.get("home") if hasattr(self, "pages") else None
        if home is not None and hasattr(home, "hide_progress"):
            home.hide_progress()

    def _install_error(self, e: str):
        home = self.pages.get("home")
        if _cancel_requested(self):
            if home is not None:
                home.hide_progress()
            return
        if home is not None:
            home.hide_progress()
        if isinstance(e, instmod.JavaMissing) and self.cfg.get("check_java", True):
            major = e.major or 21
            if dialogs.confirm(self, str(e), self.cfg.t("java_title"),
                                yes_text=f"{self.cfg.t('java_download')} Java {major}",
                                no_text=self.cfg.t("no")):
                self.switch_page("java")
                QTimer.singleShot(300, lambda: self.pages["java"]._download(major))
            self.refresh_all()
            return
        dialogs.error(self, str(e), self.cfg.t("error"))
        self.refresh_all()

    def cancel_current(self):
        worker = getattr(self, "worker", None)
        if worker is None or getattr(self, "_home_cancel_locked", False):
            return
        try:
            worker.requestInterruption()
        except RuntimeError:
            return
        self._home_cancel_requested = True
        home = self.pages.get("home") if hasattr(self, "pages") else None
        progress = getattr(home, "progress", None) if home is not None else None
        if progress is not None and hasattr(progress, "set_cancelling"):
            progress.set_cancelling(self.cfg.t("fimple_cancelling"))

    def launch_selected(self):
        inst = self.selected_instance()
        if inst is None:
            self.switch_page("instances")
            return
        self.launch_instance(inst)

    def launch_instance(self, inst: instmod.Instance):
        cfg = get_config()
        need = instmod.needs_java(inst)
        if need and cfg.get("check_java", True):
            answer = dialogs.confirm(
                self,
                f"{cfg.t('java_need_for', inst.base_mc, f'Java {need}')}\n"
                f"{cfg.t('java_download')}?",
                cfg.t("java_title"),
                yes_text=f"{cfg.t('java_download')} Java {need}",
                no_text=cfg.t("no"))
            if answer:
                self.switch_page("java")
                QTimer.singleShot(300, lambda: self.pages["java"]._download(need))
                return
        self.selected_id = inst.id
        try:
            res = instmod.launch(
                inst,
                on_log=self._queue_game_log,
                on_exit=lambda seconds, i=inst: self._queue_game_exit(i, seconds))
        except instmod.VersionMissing:
            if dialogs.confirm(self, cfg.t("version_missing", inst.mc_version),
                                cfg.t("warning"),
                                yes_text=cfg.t("reinstall"),
                                no_text=cfg.t("cancel")):
                self.start_install(inst.loader)
            return
        except Exception as e:
            dialogs.error(self, str(e), cfg.t("error"))
            return
        self.running_instance = inst
        if not self._game_timer.isActive():
            self._game_timer.start()
        cfg.save()
        if cfg.get("minimize_on_launch"):
            self.showMinimized()
        self.refresh_all()
        self.switch_page("home", force=True)
        self.plugins.emit_event("instance_launched",
                                self.plugins.instance_payload(inst))
        toast(self, f"{cfg.t('launching')}… {inst.id}", "success")

    def _queue_game_log(self, line: str) -> None:
        self._game_events.put(("log", line))

    def _queue_game_exit(self, inst: instmod.Instance, seconds: float) -> None:
        self._game_events.put(("exit", inst, seconds))

    def _drain_game_events(self) -> None:
        if self._closing:
            return
        for _ in range(300):
            try:
                kind, *payload = self._game_events.get_nowait()
            except queue.Empty:
                return
            try:
                if kind == "log":
                    self._on_game_log(payload[0])
                elif kind == "exit":
                    self._on_game_exit(payload[0], payload[1])
            except Exception as exc:
                utils.log(f"Событие игры ({kind}): {exc}", "WARN")

    def _on_game_log(self, line: str):
        if self._closing:
            return
        if hasattr(self, "pages"):
            page = self.pages.get("logs")
            if page and self.current_page == "logs":
                page.append_game(line)
            else:
                utils.log(f"[MC] {line}", "INFO")

    def _on_game_exit(self, inst: instmod.Instance, seconds: float):
        if (self.running_instance is not None
                and self.running_instance.id == inst.id):
            self.running_instance = None
        if hasattr(self, "pages"):
            page = self.pages.get("logs")
            if page:
                page.append_game(f"— {self.cfg.t('done')} "
                                 f"({utils.format_playtime(seconds)}) —")
        if inst is not None and hasattr(self, "plugins"):
            payload = self.plugins.instance_payload(inst)
            payload["seconds"] = seconds
            self.plugins.emit_event("instance_exited", payload)
        if self.current_page in ("home", "instances"):
            self.refresh_all()

    def open_instance_mods(self, inst: instmod.Instance):
        self.selected_id = inst.id
        page = self.pages.get("mods")
        if page is not None and isinstance(page, ContentPage):
            page.set_instance(inst)
        self.switch_page("mods", force=True)

    def install_mod_to_instance(self, inst: instmod.Instance, project_id: str,
                                version_id: str = ""):
        from .. import modrinth
        home = self.pages["home"]
        home.show_progress(self.cfg.t("mods_searching"))
        self._home_cancel_requested = False
        self._home_cancel_locked = False
        moddable = ("fabric", "forge", "neoforge", "quilt")
        inst_loaders = [inst.loader] if inst.loader in moddable else []
        downloading_text = self.cfg.t("downloading")

        def work(ctx):
            ctx.check_cancelled()
            versions = modrinth.versions(project_id)
            ctx.check_cancelled()
            target = None
            for v in versions:
                if v.id == version_id:
                    target = v
                    break
            if target is None:
                target = modrinth.best_version(project_id, inst_loaders, inst.base_mc)
            if target is None:
                raise RuntimeError("Версия мода не найдена")
            loaders = inst_loaders or list(target.loaders)
            ctx.status(downloading_text)
            return modrinth.install_mod(inst.path, target, ctx.progress, True,
                                        loaders, inst.base_mc,
                                        cancelled=ctx.is_cancelled)

        worker = None

        def on_finish():
            if worker is not None:
                self._on_home_worker_finished(worker)

        worker = background(
            work,
            on_result=lambda files: self._mod_done(files),
            on_error=self._install_error, parent=self,
            on_progress=self._home_progress, on_status=self._home_status,
            on_finish=on_finish)
        self.worker = worker

    def _mod_done(self, files):
        home = self.pages["home"]
        home.progress.set_done(f"{self.cfg.t('mod_installed', files[0].name[:30] if files else '')}")
        QTimer.singleShot(2000, home.hide_progress)
        self.refresh_all()
        page = self.pages.get("mods")
        if page is not None and hasattr(page, "render_installed"):
            page.render_installed()
        toast(self, self.cfg.t("mod_installed", str(len(files)) + " mods"), "success")

    def _ensure_java_scan(self):
        if self._closing:
            return
        if javamod.java_cache_state() is not None:
            return
        if is_alive(self._java_scan):
            return
        java_page = self.pages.get("java")
        if java_page is not None and is_alive(getattr(java_page, "_scan", None)):
            return

        self._java_scan_generation = javamod.java_cache_generation()

        def work(ctx):
            return javamod.detect_javas(max_age=0, cancelled=ctx.is_cancelled)

        self._java_scan = background(
            work, on_result=self._java_scanned,
            on_error=lambda e: utils.log(f"Поиск Java: {e}", "WARN"),
            on_finish=self._java_scan_finished, parent=self)

    def _java_scanned(self, _javas):
        if self.current_page not in ("home", "instances", "java"):
            return
        page = self.pages.get(self.current_page)
        if page is not None and hasattr(page, "refresh"):
            try:
                page.refresh()
            except Exception as e:
                utils.log(f"refresh после поиска Java: {e}", "WARN")

    def _java_scan_finished(self):
        self._java_scan = None
        if self._closing:
            return
        if (javamod.java_cache_state() is None
                and javamod.java_cache_generation() != self._java_scan_generation):
            QTimer.singleShot(0, self._ensure_java_scan)

    def _post_start(self):
        if self._check_updates_on_start and self.cfg.get("check_updates"):
            self.check_updates(silent=True)

    def check_updates(self, silent: bool = False):
        cfg = get_config()

        def work():
            from .. import updater

            return updater.check_update()

        self.update_worker = background(
            work, on_result=self._update_result, on_error=self._update_error, parent=self)
        if not silent:
            toast(self, cfg.t("update_checking"), "info", 1600)

    def _update_result(self, info):
        cfg = get_config()
        self.update_info = info
        cfg.set("last_update_check", time.time())
        cfg.save()
        if info.available:
            toast(self, cfg.t("update_available", info.latest.version), "warning", 6000)
        elif info.error == "repo_private":
            utils.log("Репозиторий обновлений недоступен (закрыт или переименован)",
                      "INFO")
        elif info.error:
            toast(self, cfg.t("update_failed"), "error", 3000)
        else:
            toast(self, cfg.t("update_none"), "success", 2200)

    def _update_error(self, _e: str):
        self.update_info = None

    def open_version_menu(self):
        if self._version_menu is not None:
            try:
                self._version_menu.close()
                self._version_menu.deleteLater()
            except Exception:
                pass
        self._releases_token += 1
        token = self._releases_token
        menu = dialogs.VersionMenu(self.version_label, self)
        self._version_menu = menu
        menu.chosen.connect(self._on_version_chosen)
        menu.retry.connect(self._retry_version_menu)
        menu.open()
        self._load_version_releases(menu, token, force=False)

    def _retry_version_menu(self):
        menu = self._version_menu
        if menu is None:
            return
        self._load_version_releases(menu, self._releases_token, force=True)

    def _load_version_releases(self, menu, token: int, force: bool = False):
        if not force and self._releases_cache:
            ts, releases = self._releases_cache
            if releases and time.time() - ts < 300:
                if token == self._releases_token and menu is self._version_menu:
                    menu.show_releases(releases, paths.app_version())
                return
        menu.show_loading()

        def work():
            from .. import updater

            return updater.fetch_releases()

        self._releases_worker = background(
            work,
            on_result=lambda rels, m=menu, tk=token: self._releases_ready(m, tk, rels),
            on_error=lambda e, m=menu, tk=token: self._releases_failed(m, tk, e),
            parent=self)

    def _releases_ready(self, menu, token: int, releases):
        if token != self._releases_token or menu is not self._version_menu:
            return
        releases = list(releases or [])
        self._releases_cache = (time.time(), releases)
        menu.show_releases(releases, paths.app_version())

    def _releases_failed(self, menu, token: int, error: str):
        if token != self._releases_token or menu is not self._version_menu:
            return
        menu.show_error(error)

    def _on_version_chosen(self, release):
        self.choose_launcher_version(release)

    def choose_launcher_version(self, release):
        from .. import updater

        current = paths.app_version()
        if not release or release.version == current:
            return
        if is_alive(self.worker):
            toast(self, self.cfg.t("version_wait"), "warning")
            return
        rollback = updater.compare_versions(release.version, current) < 0
        dlg = dialogs.VersionChangeDialog(current, release, rollback=rollback, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        if rollback and not dialogs.confirm(
                self,
                self.cfg.t("version_rollback_warning",
                           f"v{current}", f"v{release.version}"),
                self.cfg.t("version_rollback_warning_title"),
                yes_text=self.cfg.t("version_rollback_confirm"),
                no_text=self.cfg.t("cancel"),
                kind="warning"):
            return
        self._apply_launcher_version(release)

    def _apply_launcher_version(self, release):
        from .. import updater

        cfg = get_config()
        home = self.pages["home"]
        if self.current_page != "home":
            self.switch_page("home", force=True)
        home.show_progress(cfg.t("version_installing", f"v{release.version}"))
        self._version_target = release
        self._home_cancel_requested = False
        self._home_cancel_locked = False

        def work(ctx):
            archive = updater.download_release(
                release, ctx.progress, ctx.status,
                cancelled=ctx.is_cancelled)
            ctx.check_cancelled()
            ctx.lock_cancel()
            return updater.apply_update(archive, release, status=ctx.status)

        worker = None

        def on_finish():
            if worker is not None:
                self._on_home_worker_finished(worker)

        worker = background(
            work, on_result=self._version_change_done,
            on_error=self._version_change_error, parent=self,
            on_progress=self._version_change_progress,
            on_status=self._version_change_status,
            on_finish=on_finish)
        self.worker = worker

    def _version_change_progress(self, downloaded: int, total: int, percent: int):
        self._home_progress(downloaded, total, percent)

    def _version_change_status(self, text: str):
        home = self.pages.get("home")
        if (home is not None
                and text == get_config().t("update_extracting")):
            self._home_cancel_locked = True
            progress_row = getattr(home, "progress", None)
            if progress_row is not None:
                progress_row.set_cancellable(False)
        self._home_status(text)

    def _version_change_done(self, result):
        from .. import updater

        release = self._version_target
        self._version_target = None
        if release is None:
            return
        cfg = get_config()
        deferred = bool(getattr(result, "deferred", False))
        if not deferred:
            updater.write_version_file(release.version)
        home = self.pages.get("home")
        if home is not None:
            home.progress.set_done(cfg.t("version_installed", f"v{release.version}"))
        toast(self, f"{cfg.t('version_installed', f'v{release.version}')} · "
                    f"{cfg.t('version_restarting')}", "success", 3000)
        QTimer.singleShot(900, lambda d=deferred: self._restart_after_version_change(d))

    def _version_change_error(self, e: str):
        self._version_target = None
        cfg = get_config()
        home = self.pages.get("home")
        if home is not None:
            home.hide_progress()
        if _cancel_requested(self):
            return
        dialogs.error(self, str(e), cfg.t("version_failed"))

    def _restart_after_version_change(self, deferred: bool):
        from PySide6.QtWidgets import QApplication

        from .. import updater

        self._closing = True
        try:
            self.cfg.set("window_width", self.width())
            self.cfg.set("window_height", self.height())
            self.cfg.save()
        except Exception:
            pass
        if not deferred:
            updater.relaunch()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _ticker(self):
        page = self.pages.get(self.current_page)
        if page is not None and self.current_page in ("home", "instances"):
            if hasattr(page, "refresh"):
                try:
                    page.refresh()
                except Exception:
                    pass

    def resizeEvent(self, e):
        super().resizeEvent(e)
        page = self.pages.get("instances")
        if page is not None and hasattr(page, "render"):
            page.render()

    def closeEvent(self, e: QCloseEvent):
        from ..workers import shutdown

        self._closing = True
        try:
            self.cfg.set("window_width", self.width())
            self.cfg.set("window_height", self.height())
            self.cfg.save()
        except Exception:
            pass
        shutdown()
        if self.running_instance is not None:
            r = dialogs.confirm(
                self, "Игра ещё запущена. Закрыть лаунчер?",
                self.cfg.t("warning"), yes_text=self.cfg.t("yes"),
                no_text=self.cfg.t("no"))
            if not r:
                self._closing = False
                e.ignore()
                return
        try:
            self.plugins.unload_all()
        except Exception as exc:
            utils.log(f"Выгрузка плагинов: {exc}", "WARN")
        super().closeEvent(e)

    def restart(self):
        from .. import updater

        updater.relaunch()

    def show_message(self, text: str, kind: str = "info"):
        toast(self, text, kind)


def run_main_window() -> int:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setApplicationName("Fimple Launcher")
    app.setApplicationDisplayName("Fimple Launcher")
    win = MainWindow()
    win.show()
    return app.exec()
