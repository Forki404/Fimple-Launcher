from __future__ import annotations

import webbrowser
from typing import Callable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QProgressBar, QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget)

from .. import appicon, modrinth, paths
from ..config import get_config
from . import icons, theme
from .widgets import (Badge, Card, Chip, ComboBox, ElidedLabel, FlatCard, GhostButton,
                      IconButton, PrimaryButton, RoundCheckBox, ScrollArea, SearchBox,
                      developer_badge, label, network_image, round_pixmap, spacer, title)


def _apply(parent: QWidget) -> None:
    dlg = QDialog(parent)
    dlg.setStyleSheet(theme.stylesheet(get_config().get("accent", "blue")))
    return dlg


def message(parent, text: str, kind: str = "info", title_text: str = "") -> QMessageBox:
    icons_map = {"info": QMessageBox.Information, "warning": QMessageBox.Warning,
                 "error": QMessageBox.Critical, "question": QMessageBox.Question}
    box = QMessageBox(parent)
    box.setIcon(icons_map.get(kind, QMessageBox.Information))
    box.setText(text)
    box.setWindowTitle(title_text or get_config().t("app_title"))
    box.setTextInteractionFlags(Qt.TextSelectableByMouse)
    box.setStyleSheet(theme.stylesheet(get_config().get("accent", "blue")))
    btn = box.addButton(get_config().t("ok"), QMessageBox.AcceptRole)
    btn.setObjectName("Primary")
    btn.setMinimumWidth(96)
    box.exec()
    return box


def info(parent, text: str, title_text: str = "") -> None:
    message(parent, text, "info", title_text)


def warn(parent, text: str, title_text: str = "") -> None:
    message(parent, text, "warning", title_text)


def error(parent, text: str, title_text: str = "") -> None:
    message(parent, text, "error", title_text)


def confirm(parent, text: str, title_text: str = "", yes_text: str = "",
            no_text: str = "", kind: str = "question") -> bool:
    icons_map = {"info": QMessageBox.Information, "warning": QMessageBox.Warning,
                 "error": QMessageBox.Critical, "question": QMessageBox.Question}
    box = QMessageBox(parent)
    box.setIcon(icons_map.get(kind, QMessageBox.Question))
    box.setText(text)
    box.setWindowTitle(title_text or get_config().t("warning"))
    box.setStyleSheet(theme.stylesheet(get_config().get("accent", "blue")))
    yes = box.addButton(yes_text or get_config().t("yes"), QMessageBox.YesRole)
    no = box.addButton(no_text or get_config().t("no"), QMessageBox.NoRole)
    yes.setObjectName("Primary")
    yes.setMinimumWidth(96)
    no.setMinimumWidth(96)
    box.exec()
    return box.clickedButton() is yes


def text_input(parent, title_text: str, placeholder: str = "", value: str = "") -> Optional[str]:
    dlg = QDialog(parent)
    dlg.setWindowTitle(title_text)
    dlg.setModal(True)
    dlg.setMinimumWidth(420)
    dlg.setStyleSheet(theme.stylesheet(get_config().get("accent", "blue")))
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(22, 20, 22, 18)
    lay.setSpacing(14)
    lay.addWidget(label(title_text, size=17, bold=True))
    edit = QLineEdit(value)
    edit.setPlaceholderText(placeholder)
    edit.selectAll()
    lay.addWidget(edit)
    row = QHBoxLayout()
    row.addStretch(1)
    cancel = GhostButton(get_config().t("cancel"))
    ok = PrimaryButton(get_config().t("ok"))
    row.addWidget(cancel)
    row.addWidget(ok)
    lay.addLayout(row)

    def accept():
        dlg.accept()

    ok.clicked.connect(accept)
    edit.returnPressed.connect(accept)
    cancel.clicked.connect(dlg.reject)
    edit.setFocus()
    if dlg.exec() == QDialog.Accepted:
        return edit.text().strip() or None
    return None


class ThirdPartyPluginDialog(QDialog):
    def __init__(self, manifest, parent=None):
        super().__init__(parent)
        cfg = get_config()
        self.manifest = manifest
        self.setWindowTitle(cfg.t("plugin_warning_title"))
        self.setModal(True)
        self.setMinimumWidth(540)
        self.setStyleSheet(theme.stylesheet(cfg.get("accent", "blue")))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(14)

        head = QHBoxLayout()
        head.setSpacing(12)
        ico = QLabel()
        ico.setPixmap(icons.make_pixmap("alert", theme.WARNING, 30))
        ico.setAlignment(Qt.AlignTop)
        head.addWidget(ico, 0, Qt.AlignTop)
        box = QVBoxLayout()
        box.setSpacing(3)
        box.addWidget(label(cfg.t("plugin_warning_header"), size=18, bold=True))
        meta_row = QHBoxLayout()
        meta_row.setSpacing(5)
        meta_row.addWidget(label(
            f"{manifest.name} · {manifest.author}",
            size=12, color=theme.TEXT_DIM))
        badge = developer_badge(manifest.author)
        if badge is not None:
            meta_row.addWidget(badge, 0, Qt.AlignVCenter)
        meta_row.addWidget(label(
            f"· v{manifest.version}",
            size=12, color=theme.TEXT_DIM))
        meta_row.addStretch(1)
        box.addLayout(meta_row)
        head.addLayout(box, 1)
        lay.addLayout(head)

        card = FlatCard()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(8)
        if manifest.description:
            cl.addWidget(label(manifest.description, size=12, color=theme.TEXT_DIM,
                               wrap=True))
        warning = label(
            cfg.t("plugin_warning_text", manifest.name, manifest.author,
                  manifest.version),
            size=12, color=theme.TEXT, wrap=True)
        cl.addWidget(warning)
        lay.addWidget(card)

        self.check = RoundCheckBox(cfg.t("plugin_warning_check"))
        lay.addWidget(self.check)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch(1)
        cancel = GhostButton(cfg.t("cancel"))
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.continue_btn = PrimaryButton(cfg.t("plugin_warning_continue"))
        self.continue_btn.setEnabled(False)
        self.continue_btn.clicked.connect(self.accept)
        row.addWidget(self.continue_btn)
        lay.addLayout(row)

        self.check.stateChanged.connect(
            lambda _state: self.continue_btn.setEnabled(self.check.isChecked()))


class ElyLoginDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(get_config().t("ely_title"))
        self.setModal(True)
        self.setFixedWidth(430)
        self.setStyleSheet(theme.stylesheet(get_config().get("accent", "blue")))
        self.result_account = None
        self._worker = None
        self._logging_in = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(14)

        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(icons.ely_logo_pixmap(
            34, theme.accent(get_config().get("accent"))))
        head.addWidget(logo)
        head.addSpacing(6)
        box = QVBoxLayout()
        box.setSpacing(2)
        box.addWidget(label(get_config().t("ely_title"), size=18, bold=True))
        box.addWidget(label("authserver.ely.by", obj="Mono"))
        head.addLayout(box)
        head.addStretch(1)
        lay.addLayout(head)

        self.email = QLineEdit()
        self.email.setPlaceholderText(get_config().t("ely_email"))
        self.password = QLineEdit()
        self.password.setPlaceholderText(get_config().t("ely_password"))
        self.password.setEchoMode(QLineEdit.Password)
        lay.addWidget(self.email)
        lay.addWidget(self.password)
        lay.addWidget(label(get_config().t("password_not_saved"), size=11,
                            color=theme.TEXT_MUTED))

        self.status = label("", size=12, color=theme.DANGER)
        self.status.setWordWrap(True)
        self.status.setVisible(False)
        lay.addWidget(self.status)

        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setFixedHeight(6)
        self.busy.setTextVisible(False)
        self.busy.setVisible(False)
        lay.addWidget(self.busy)

        row = QHBoxLayout()
        self.show_btn = GhostButton("")
        self.show_btn.setIcon(icons.make_icon("search", theme.TEXT_DIM, 16))
        self.show_btn.setFixedWidth(38)
        self.show_btn.setToolTip(get_config().t("show_password"))
        self.show_btn.clicked.connect(self._toggle_pw)
        row.addWidget(self.show_btn)
        row.addStretch(1)
        cancel = GhostButton(get_config().t("cancel"))
        self.ok_btn = PrimaryButton(get_config().t("add_account"))
        row.addWidget(cancel)
        row.addWidget(self.ok_btn)
        lay.addLayout(row)

        cancel.clicked.connect(self.reject)
        self.ok_btn.clicked.connect(self._login)
        self.password.returnPressed.connect(self._login)
        self.email.setFocus()

    def _toggle_pw(self):
        show = self.password.echoMode() == QLineEdit.Password
        self.password.setEchoMode(QLineEdit.Normal if show else QLineEdit.Password)

    def _login(self):
        from .. import accounts
        from ..workers import background

        if self._logging_in:
            return
        self.status.setVisible(False)
        email, pw = self.email.text().strip(), self.password.text()
        if not email or not pw:
            self.status.setText(get_config().t("fill_both_fields"))
            self.status.setVisible(True)
            return

        self._set_busy(True, get_config().t("signing_in"))

        def work():
            store = accounts.store()
            account = store.login_ely(email, pw)
            try:
                store.fetch_avatar(account)
            except Exception:
                pass
            return account

        self._logging_in = True
        self._worker = background(work, on_result=self._logged_in,
                                  on_error=self._login_error,
                                  on_finish=self._login_finished, parent=self)

    def _login_finished(self) -> None:
        self._logging_in = False
        self._worker = None

    def _set_busy(self, busy: bool, text: str = "") -> None:
        self.busy.setVisible(busy)
        self.ok_btn.setEnabled(not busy)
        self.email.setEnabled(not busy)
        self.password.setEnabled(not busy)
        self.show_btn.setEnabled(not busy)
        if busy:
            self.ok_btn.setText(text or "…")

    def _logged_in(self, account) -> None:
        self._set_busy(False)
        self.ok_btn.setText(get_config().t("add_account"))
        self.result_account = account
        self.accept()

    def _login_error(self, e: str) -> None:
        self._set_busy(False)
        self.ok_btn.setText(get_config().t("add_account"))
        self.status.setText(f"{get_config().t('ely_failed')}: {e}")
        self.status.setVisible(True)
        self.password.selectAll()
        self.password.setFocus()


class VersionPicker(QWidget):
    def __init__(self, parent=None, compact: bool = False):
        super().__init__(parent)
        self.versions: List[Tuple[str, str, int]] = []
        self.query = ""
        self.filter = "release"
        self.chosen = ""
        self.on_choose: Callable[[str], None] = lambda v: None
        self._loading = True

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(9)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.search = SearchBox(get_config().t("search_versions"))
        self.search.textChanged.connect(self._on_search)
        top.addWidget(self.search, 1)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.chips: dict = {}
        for key, text_key in (("release", "type_release"), ("snapshot", "type_snapshot"),
                              ("all", "type_all")):
            chip = Chip(get_config().t(text_key))
            chip.setProperty("key", key)
            chip.clicked.connect(lambda _=False, k=key: self._set_filter(k))
            self.group.addButton(chip)
            self.chips[key] = chip
            top.addWidget(chip)
            if key == self.filter:
                chip.setChecked(True)
        lay.addLayout(top)

        self.scroll = ScrollArea()
        self.inner = QWidget()
        self.list_layout = QVBoxLayout(self.inner)
        self.list_layout.setContentsMargins(0, 0, 6, 0)
        self.list_layout.setSpacing(5)
        self.scroll.setWidget(self.inner)
        self.scroll.setWidgetResizable(True)
        self.scroll.setMinimumHeight(220 if compact else 300)
        self.scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.scroll.setMaximumHeight(340 if compact else 440)
        lay.addWidget(self.scroll, 1)

        self.status = label(get_config().t("versions_loading"), obj="Hint")
        self.status.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.status)

        self.empty = label(get_config().t("empty_search"), obj="Hint")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setVisible(False)
        lay.addWidget(self.empty)

        self.reload_btn = GhostButton(get_config().t("refresh"), icon_name="refresh")
        self.reload_btn.clicked.connect(self.load)
        self.reload_btn.setVisible(False)
        lay.addWidget(self.reload_btn, 0)

        self.load()

    def load(self) -> None:
        from .. import instances as instmod
        from ..workers import background

        self._loading = True
        self._clear()
        self.status.setVisible(True)
        self.reload_btn.setVisible(False)
        self.status.setText(get_config().t("versions_loading"))

        def work():
            return instmod.fetch_versions(force=True)

        self.worker = background(work, on_result=self._filled, on_error=self._failed)

    def _failed(self, e: str) -> None:
        self._loading = False
        cfg = get_config()
        if "minecraft_launcher_lib" in e or "No module named" in e:
            hint = cfg.t("versions_need_lib")
        else:
            hint = cfg.t("versions_error")
        self.status.setText(hint)
        self.status.setToolTip(e.splitlines()[0][:200] if e else "")
        self.reload_btn.setVisible(True)
        QTimer.singleShot(0, self.show_manual_hint)

    def _filled(self, versions) -> None:
        self.versions = versions or []
        self._loading = False
        self.status.setVisible(not self.versions)
        if not self.versions:
            self.status.setText(get_config().t("versions_error"))
            self.reload_btn.setVisible(True)
        self.render()

    def show_manual_hint(self) -> None:
        if self.versions or self._loading or not self.reload_btn.isVisible():
            return
        self.status.setText(get_config().t("versions_manual_hint"))

    def _clear(self) -> None:
        while self.list_layout.count():
            item = self.list_layout.takeAt(0)
            w = item.widget()
            if w:
                w.setParent(None)
                w.deleteLater()

    def _on_search(self, text: str) -> None:
        self.query = text.strip().lower()
        self.render()

    def _set_filter(self, key: str) -> None:
        self.filter = key
        self.render()

    def visible_versions(self) -> List[Tuple[str, str, int]]:
        out = []
        for vid, vtype, _stamp in self.versions:
            if self.filter != "all" and vtype != self.filter:
                continue
            if self.query and self.query not in vid.lower():
                continue
            out.append((vid, vtype, _stamp))
        return out

    def render(self) -> None:
        from .. import instances as instmod

        self._clear()
        items = self.visible_versions()
        self.empty.setVisible(bool(self.versions) and not items)
        for vid, vtype, _stamp in items[:400]:
            row = self._row(vid, vtype, instmod)
            self.list_layout.addWidget(row)
            self.list_layout.setAlignment(row, Qt.AlignTop)
        self.list_layout.addStretch(1)

    def _row(self, vid: str, vtype: str, instmod) -> QWidget:
        cfg = get_config()
        installed = instmod.version_installed(vid)
        card = Card(clickable=True, selected=(vid == self.chosen))
        card.setFixedHeight(42)
        lay = QHBoxLayout(card)
        lay.setContentsMargins(12, 3, 10, 3)
        lay.setSpacing(9)
        lay.setAlignment(Qt.AlignVCenter)

        if installed:
            check = QLabel()
            check.setPixmap(icons.make_pixmap("check", theme.SUCCESS, 15))
            check.setFixedWidth(15)
            lay.addWidget(check, 0, Qt.AlignVCenter)
        else:
            lay.addSpacing(15)

        lay.addWidget(label(vid, size=13, bold=True), 0)
        if vtype != "release":
            lay.addWidget(Badge(cfg.t(f"type_{vtype}"), theme.WARNING), 0)
        if installed:
            lay.addWidget(Badge(cfg.t("installed"), theme.SUCCESS), 0)
        lay.addStretch(1)

        card.clicked.connect(lambda _=False, v=vid: self.choose(v))
        return card

    def choose(self, version_id: str) -> None:
        self.chosen = version_id
        self.search.setText(version_id)
        self.filter = "all"
        chip = self.chips.get("all")
        if chip is not None:
            chip.setChecked(True)
        self.render()
        self.on_choose(version_id)


class InstallDialog(QDialog):
    def __init__(self, loader: str = "vanilla", parent=None,
                 versions: Optional[List[str]] = None):
        super().__init__(parent)
        t = get_config().t
        self.loader = loader
        self.setWindowTitle(t(f"install_{loader}"))
        self.setModal(True)
        self.resize(620, 700 if loader != "vanilla" else 640)
        self.setMinimumWidth(560)
        self.setStyleSheet(theme.stylesheet(get_config().get("accent", "blue")))
        self.chosen_mc = ""
        self.chosen_loader = ""
        self.status = label("", size=12, color=theme.WARNING)
        self.status.setVisible(False)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(13)

        head = QHBoxLayout()
        glyph = {"vanilla": "grass", "forge": "hammer", "fabric": "layers",
                 "quilt": "layers", "neoforge": "hammer", "optifine": "sun"}.get(loader, "cube")
        logo = QLabel()
        logo.setPixmap(icons.make_pixmap(glyph, theme.accent(get_config().get("accent")), 30))
        head.addWidget(logo)
        head.addSpacing(6)
        box = QVBoxLayout()
        box.setSpacing(2)
        box.addWidget(label(t(f"install_{loader}"), size=18, bold=True))
        box.addWidget(label(self._subtitle(loader), obj="Hint"))
        head.addLayout(box)
        head.addStretch(1)
        lay.addLayout(head)

        lay.addWidget(label(t("enter_version"), size=12, color=theme.TEXT_DIM, bold=True))
        last = get_config().get("last_version") or ""
        self.mc_edit = QLineEdit()
        self.mc_edit.setText(last)
        self.mc_edit.setPlaceholderText(t("enter_version_hint"))
        lay.addWidget(self.status)
        if loader in ("forge", "fabric", "quilt", "neoforge", "optifine"):
            self.java_hint = label("", obj="Hint")
        lay.addWidget(self.mc_edit)

        self.picker = VersionPicker(self)
        self.picker.on_choose = self._on_pick
        if last:
            self.picker.chosen = last
            self.picker.search.setText(last)
        lay.addWidget(self.picker, 1)
        lay.addStretch(0)

        if loader in ("forge", "fabric", "quilt", "neoforge", "optifine"):
            lay.addWidget(label(t("enter_loader_version"), size=12,
                                color=theme.TEXT_DIM, bold=True))
            self.loader_edit = QLineEdit()
            self.loader_edit.setText(get_config().get("last_loader_version") or "")
            self.loader_edit.setPlaceholderText(t("enter_loader_version_hint") +
                                                " — " + t("auto_latest"))
            lay.addWidget(self.loader_edit)
            lay.addWidget(self.java_hint)
            self._update_java_hint(self.mc_edit.text())

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = GhostButton(t("cancel"))
        self.ok_btn = PrimaryButton(t("install"))
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok_btn)
        lay.addLayout(buttons)
        cancel.clicked.connect(self.reject)
        self.ok_btn.clicked.connect(self._accept)
        self.mc_edit.textChanged.connect(self._update_java_hint)
        self.mc_edit.setFocus()

    def _on_pick(self, version_id: str) -> None:
        self.mc_edit.setText(version_id)
        self._update_java_hint(version_id)

    @staticmethod
    def _subtitle(loader: str) -> str:
        return {
            "vanilla": "Официальная версия Mojang",
            "forge": "Моды через Minecraft Forge",
            "fabric": "Лёгкие моды, быстрая загрузка",
            "quilt": "Форк Fabric с поддержкой Forge-модов",
            "neoforge": "Современный Forge",
            "optifine": "Оптимизация FPS и анимации",
        }.get(loader, "")

    def _update_java_hint(self, text: str):
        from .. import java as javamod

        text = (text or "").strip()
        if not hasattr(self, "java_hint"):
            return
        if not text:
            self.java_hint.setText("")
            return
        need = javamod.required_java(text)
        self.java_hint.setText(get_config().t("java_need_for", text, f"Java {need}"))

    def _accept(self):
        mc = self.mc_edit.text().strip() or self.picker.chosen
        if not mc:
            self.mc_edit.setFocus()
            self.status.setText(get_config().t("enter_version_required"))
            self.status.setVisible(True)
            return
        self.status.setVisible(False)
        self.chosen_mc = mc
        self.chosen_loader = self.loader_edit.text().strip() if hasattr(self, "loader_edit") else ""
        self.accept()


class ModVersionsDialog(QDialog):
    installed = Signal(str, str)

    def __init__(self, project: modrinth.Project, loaders: Sequence[str] = (),
                 game_version: str = "", parent=None,
                 content_type: str = "mod"):
        super().__init__(parent)
        self.project = project
        self.loaders = [l for l in loaders if l]
        self.game_version = game_version or ""
        self.content_type = modrinth.content_type_key(content_type)
        self._versions: List[modrinth.ModVersion] = []
        self._compatible: List[modrinth.ModVersion] = []
        self._current: Optional[modrinth.ModVersion] = None
        t = get_config().t
        accent = get_config().get("accent", "blue")
        glyph = {"mod": "package", "shader": "sun",
                 "resourcepack": "layers"}.get(self.content_type, "package")
        self._glyph = glyph
        version_key = {"mod": "mod_version", "shader": "shader_version",
                       "resourcepack": "resourcepack_version"}.get(
                           self.content_type, "mod_version")
        self.setWindowTitle(project.title)
        self.setModal(True)
        self.setFixedWidth(660)
        self.resize(660, 470)
        self.setStyleSheet(theme.stylesheet(accent))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(12)
        if project.icon:
            head.addWidget(network_image(project.icon, 52))
        else:
            box_icon = QLabel()
            box_icon.setPixmap(icons.make_pixmap(glyph, theme.accent(accent), 46))
            box_icon.setFixedSize(52, 52)
            box_icon.setAlignment(Qt.AlignCenter)
            head.addWidget(box_icon)
        info_box = QVBoxLayout()
        info_box.setSpacing(3)
        info_box.addWidget(ElidedLabel(project.title, size=19, bold=True))
        if project.description:
            desc = project.description.strip()
            if len(desc) > 240:
                desc = desc[:239].rstrip() + "…"
            d = label(desc, obj="Hint", wrap=True)
            d.setMaximumWidth(520)
            info_box.addWidget(d)
        meta = QHBoxLayout()
        meta.setSpacing(8)
        meta.addWidget(Badge(f"↓ {project.downloads_text()}", theme.TEXT_MUTED))
        if project.author:
            meta.addWidget(Badge(project.author, theme.TEXT_MUTED))
        info_box.addLayout(meta)
        head.addLayout(info_box, 1)
        open_btn = GhostButton(t("open_modrinth"), icon_name="external")
        open_btn.clicked.connect(lambda: __import__("webbrowser").open(project.url))
        head.addWidget(open_btn, 0)
        lay.addLayout(head)
        lay.addWidget(_divider())

        target_card = FlatCard()
        target_row = QHBoxLayout(target_card)
        target_row.setContentsMargins(12, 9, 12, 9)
        target_row.setSpacing(8)
        target_row.addWidget(label(t("enter_version"), obj="Dim"))
        target_row.addWidget(Badge(
            self.game_version or "—",
            theme.accent(accent) if self.game_version else theme.TEXT_MUTED))
        if self.content_type == "mod":
            target_row.addSpacing(10)
            target_row.addWidget(label(t("loader"), obj="Dim"))
            if self.loaders:
                for loader in self.loaders:
                    target_row.addWidget(Badge(self._loader_label(loader), theme.INFO))
            else:
                target_row.addWidget(Badge("—", theme.TEXT_MUTED))
        target_row.addStretch(1)
        lay.addWidget(target_card)

        pick = QHBoxLayout()
        pick.setSpacing(10)
        pick.addWidget(label(t(version_key), size=13, bold=True))
        self.version_combo = ComboBox()
        self.version_combo.setMinimumHeight(36)
        self.version_combo.setMaxVisibleItems(16)
        self.version_combo.setEnabled(False)
        self.version_combo.currentIndexChanged.connect(self._on_version_changed)
        pick.addWidget(self.version_combo, 1)
        lay.addLayout(pick)

        self.details = FlatCard()
        dl = QVBoxLayout(self.details)
        dl.setContentsMargins(14, 11, 14, 12)
        dl.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.detail_name = ElidedLabel("", size=15, bold=True)
        top.addWidget(self.detail_name, 1)
        self.detail_type = Badge("")
        top.addWidget(self.detail_type)
        self.detail_downloads = Badge("", theme.TEXT_MUTED)
        top.addWidget(self.detail_downloads)
        dl.addLayout(top)
        self.detail_file = ElidedLabel("", size=12, color=theme.TEXT_DIM)
        dl.addWidget(self.detail_file)
        self.detail_mc = ElidedLabel("", size=12, color=theme.TEXT_DIM)
        dl.addWidget(self.detail_mc)
        self.detail_loaders = ElidedLabel("", size=12, color=theme.TEXT_DIM)
        dl.addWidget(self.detail_loaders)
        self.detail_deps = ElidedLabel("", size=12, color=theme.TEXT_DIM)
        dl.addWidget(self.detail_deps)
        self.details.setVisible(False)
        lay.addWidget(self.details)
        lay.addStretch(1)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.status = label(t("downloading"), obj="Hint")
        bottom.addWidget(self.status, 1)
        cancel = GhostButton(t("cancel"))
        cancel.clicked.connect(self.reject)
        bottom.addWidget(cancel)
        self.install_btn = PrimaryButton(t("install_mod"))
        self.install_btn.setMinimumWidth(130)
        self.install_btn.set_accent_icon("download", 15)
        self.install_btn.setEnabled(False)
        self.install_btn.clicked.connect(self._install)
        bottom.addWidget(self.install_btn)
        lay.addLayout(bottom)

        self._load()

    def _loader_label(self, loader: str) -> str:
        t = get_config().t
        key = f"loader_{loader}"
        text = t(key)
        return text if text != key else loader.capitalize()

    def _target_text(self) -> str:
        parts = []
        if self.game_version:
            parts.append(f"Minecraft {self.game_version}")
        if self.loaders:
            parts.append(", ".join(self._loader_label(l) for l in self.loaders))
        return " · ".join(parts) or "—"

    def _type_text(self, version_type: str) -> str:
        t = get_config().t
        key = f"version_type_{version_type}"
        text = t(key)
        return text if text != key else version_type.capitalize()

    def _combo_text(self, v: modrinth.ModVersion) -> str:
        if v.version_type == "release":
            return v.version_number
        return f"{v.version_number} · {self._type_text(v.version_type)}"

    def _load(self):
        from ..workers import background

        self.status.setText(get_config().t("downloading"))

        def work():
            return modrinth.versions(self.project.id)

        self.worker = background(work, on_result=self._fill, on_error=self._err)

    def _err(self, e: str):
        self.status.setText(f"{get_config().t('mods_error')}: {e}")

    def _fill(self, versions=None):
        t = get_config().t
        self._versions = list(versions or [])
        self._compatible = modrinth.compatible_versions(
            self._versions, self.loaders, self.game_version)
        self.version_combo.blockSignals(True)
        self.version_combo.clear()
        for v in self._compatible:
            self.version_combo.addItem(self._combo_text(v), v.id)
        self.version_combo.blockSignals(False)
        if not self._compatible:
            self.details.setVisible(False)
            self.install_btn.setEnabled(False)
            self.version_combo.setEnabled(False)
            self.status.setText(t("no_compatible_versions", self._target_text()))
            return
        default_idx = next(
            (i for i, v in enumerate(self._compatible) if v.version_type == "release"), 0)
        self.version_combo.setCurrentIndex(default_idx)
        self.version_combo.setEnabled(True)
        self.install_btn.setEnabled(True)
        self.details.setVisible(True)
        self._on_version_changed(self.version_combo.currentIndex())
        self.status.setText(t("versions_available", len(self._compatible)))

    def _on_version_changed(self, idx: int):
        if idx < 0 or idx >= len(self._compatible):
            self._current = None
            self.install_btn.setEnabled(False)
            return
        v = self._compatible[idx]
        self._current = v
        self.install_btn.setEnabled(True)
        t = get_config().t
        self.detail_name.setText(v.version_number)
        self.detail_type.setText(self._type_text(v.version_type))
        self.detail_type.set_color(
            theme.WARNING if v.version_type != "release" else theme.SUCCESS)
        self.detail_downloads.setText(f"↓ {v.downloads_text()}")
        f = v.file or {}
        fname = f.get("filename", "—")
        self.detail_file.setText(f"{t('file')}: {fname}")
        self.detail_file.setToolTip(f.get("filename", ""))
        full_mc = ", ".join(v.game_versions) or "—"
        self.detail_mc.setText(f"{t('game_versions')}: {v.mc_text() or '—'}")
        self.detail_mc.setToolTip(full_mc)
        loaders_text = ", ".join(self._loader_label(l) for l in v.loaders) or \
            v.loader_text() or "—"
        self.detail_loaders.setText(f"{t('loaders')}: {loaders_text}")
        self.detail_loaders.setToolTip(loaders_text)
        if v.dependencies:
            self.detail_deps.setText(f"{t('dependencies')}: {len(v.dependencies)}")
            self.detail_deps.setVisible(True)
        else:
            self.detail_deps.setVisible(False)

    def _install(self):
        if not self._current:
            return
        self.installed.emit(self.project.id, self._current.id)
        self.accept()


class ChooseInstanceDialog(QDialog):
    def __init__(self, instances, parent=None, title_text: str = ""):
        super().__init__(parent)
        self.setWindowTitle(title_text or get_config().t("select_instance_for_mod"))
        self.setModal(True)
        self.setFixedWidth(460)
        self.setStyleSheet(theme.stylesheet(get_config().get("accent", "blue")))
        self.chosen = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(label(self.windowTitle(), size=16, bold=True))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        il = QVBoxLayout(inner)
        il.setContentsMargins(0, 0, 0, 0)
        il.setSpacing(8)
        for inst in instances:
            card = Card()
            card.setObjectName("CardFlat")
            h = QHBoxLayout(card)
            h.setContentsMargins(14, 10, 14, 10)
            h.addWidget(QLabel(inst.label))
            h.addWidget(label(inst.base_mc, obj="Dim"))
            h.addStretch(1)
            btn = PrimaryButton(get_config().t("start"))
            btn.setFixedWidth(90)
            btn.clicked.connect(lambda i=inst: self._pick(i))
            h.addWidget(btn)
            il.addWidget(card)
        scroll.setWidget(inner)
        lay.addWidget(scroll)
        cancel = GhostButton(get_config().t("cancel"))
        cancel.clicked.connect(self.reject)
        lay.addWidget(cancel, 0)

    def _pick(self, inst):
        self.chosen = inst
        self.accept()


class VersionRow(QFrame):
    chosen = Signal(object)

    def __init__(self, release, current: str, latest: str, parent=None):
        super().__init__(parent)
        cfg = get_config()
        t = cfg.t
        self.release = release
        is_current = release.version == current
        is_latest = bool(latest) and release.version == latest
        self._clickable = not is_current
        if is_current:
            self.setObjectName("VersionRowCurrent")
        elif is_latest:
            self.setObjectName("VersionRowLatest")
        else:
            self.setObjectName("VersionRow")
        self.setAttribute(Qt.WA_Hover, True)
        self.setFixedHeight(44)
        self.setCursor(Qt.PointingHandCursor if self._clickable else Qt.ArrowCursor)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(11, 5, 9, 5)
        lay.setSpacing(7)
        ver = label(f"v{release.version}", size=13, bold=True)
        ver.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay.addWidget(ver)
        if is_current:
            badge = Badge(t("version_current"), theme.accent(cfg.get("accent")))
            badge.setAttribute(Qt.WA_TransparentForMouseEvents)
            lay.addWidget(badge)
        if is_latest:
            badge = Badge(t("version_latest"), theme.SUCCESS)
            badge.setAttribute(Qt.WA_TransparentForMouseEvents)
            lay.addWidget(badge)
        if release.prerelease:
            badge = Badge(t("version_prerelease"), theme.WARNING)
            badge.setAttribute(Qt.WA_TransparentForMouseEvents)
            lay.addWidget(badge)
        lay.addStretch(1)
        if self._clickable:
            arrow = QLabel()
            arrow.setPixmap(icons.make_pixmap("chevron-right", theme.TEXT_MUTED, 14))
            arrow.setAttribute(Qt.WA_TransparentForMouseEvents)
            lay.addWidget(arrow)
        if release.name and release.name != release.tag:
            self.setToolTip(release.name)

    def mouseReleaseEvent(self, e):
        if self._clickable and e.button() == Qt.LeftButton:
            self.chosen.emit(self.release)
            e.accept()
            return
        super().mouseReleaseEvent(e)


class VersionMenu(QFrame):
    chosen = Signal(object)
    retry = Signal()

    WIDTH = 330
    LIST_MAX = 356

    def __init__(self, anchor: QWidget, parent=None):
        super().__init__(parent)
        cfg = get_config()
        t = cfg.t
        accent_name = cfg.get("accent", "blue")
        a = theme.accent(accent_name)
        self._anchor = anchor
        self._rows = []

        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedWidth(self.WIDTH)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.panel = QFrame()
        self.panel.setObjectName("VersionMenu")
        outer.addWidget(self.panel)

        lay = QVBoxLayout(self.panel)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(8)
        ico = QLabel()
        ico.setPixmap(icons.make_pixmap("shield", a, 17))
        head.addWidget(ico)
        head.addWidget(label(t("version_menu_title"), size=13, bold=True), 1)
        self.current_label = label(f"v{paths.app_version()}", size=11,
                                   color=theme.TEXT_MUTED)
        head.addWidget(self.current_label)
        lay.addLayout(head)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet(
            "QScrollArea{background:transparent;border:none;}"
            "QScrollArea > QWidget > QWidget{background:transparent;}")
        self.inner = QWidget()
        self.inner.setStyleSheet("background:transparent;")
        self.list_layout = QVBoxLayout(self.inner)
        self.list_layout.setContentsMargins(0, 0, 2, 0)
        self.list_layout.setSpacing(4)
        self.scroll.setWidget(self.inner)
        self.scroll.setVisible(False)
        lay.addWidget(self.scroll)

        self.status = label(t("version_menu_loading"), obj="Hint")
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setWordWrap(True)
        lay.addWidget(self.status)

        self.retry_btn = GhostButton(t("retry"), icon_name="refresh")
        self.retry_btn.clicked.connect(self.retry.emit)
        self.retry_btn.setVisible(False)
        lay.addWidget(self.retry_btn, 0, Qt.AlignHCenter)

        success_bg = f"rgba(34, 197, 94, 0.12)"
        if theme.is_minecraft():
            menu_border = (f"border: 2px solid {theme.SHADOW};"
                           f"border-top-color: {theme.HILITE};"
                           f"border-left-color: {theme.HILITE};")
            row_border = (f"border: 2px solid {theme.SHADOW};"
                          f"border-top-color: {theme.HILITE};"
                          f"border-left-color: {theme.HILITE};")
            row_hover_border = theme.accent(accent_name)
        else:
            menu_border = f"border: 1px solid {theme.BORDER_LIGHT};"
            row_border = "border: 1px solid transparent;"
            row_hover_border = theme.BORDER_LIGHT
        row_radius = theme.RADIUS_CONTROL
        self.setStyleSheet(theme.stylesheet(accent_name) + f"""
        #VersionMenu {{
            background: {theme.CARD};
            {menu_border}
            border-radius: {theme.RADIUS_PANEL}px;
        }}
        #VersionRow {{
            background: transparent;
            {row_border}
            border-radius: {row_radius}px;
        }}
        #VersionRow:hover {{
            background: {theme.CARD_HOVER};
            border-color: {row_hover_border};
        }}
        #VersionRowLatest {{
            background: {success_bg};
            border: 1px solid {theme.mix(theme.SUCCESS, theme.BORDER, 0.45)};
            border-radius: {row_radius}px;
        }}
        #VersionRowLatest:hover {{
            background: rgba(34, 197, 94, 0.20);
            border-color: {theme.SUCCESS};
        }}
        #VersionRowCurrent {{
            background: {theme.accent_soft(accent_name, 48)};
            border: 1px solid {a};
            border-radius: {row_radius}px;
        }}
        #VersionRowCurrent:hover {{
            background: {theme.accent_soft(accent_name, 64)};
        }}
        """)

    def open(self) -> None:
        self.show_loading()
        self._place()
        self.show()
        self.raise_()

    def _place(self) -> None:
        self.adjustSize()
        anchor = self._anchor
        if anchor is None:
            return
        pos = anchor.mapToGlobal(QPoint(0, 0))
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        x = pos.x()
        y = pos.y() - self.height() - 6
        if y < geo.top() + 8:
            y = pos.y() + anchor.height() + 6
        x = max(geo.left() + 8, min(x, geo.right() - self.width() - 8))
        y = max(geo.top() + 8, min(y, geo.bottom() - self.height() - 8))
        self.move(x, y)

    def _clear(self) -> None:
        self._rows = []
        while self.list_layout.count():
            item = self.list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def show_loading(self) -> None:
        self._clear()
        self.scroll.setVisible(False)
        self.status.setText(get_config().t("version_menu_loading"))
        self.status.setVisible(True)
        self.status.setToolTip("")
        self.retry_btn.setVisible(False)
        self._place()

    def show_error(self, message: str = "") -> None:
        self._clear()
        self.scroll.setVisible(False)
        self.status.setText(get_config().t("version_menu_error"))
        self.status.setVisible(True)
        self.status.setToolTip((message or "").splitlines()[0][:240])
        self.retry_btn.setVisible(True)
        self._place()

    def show_releases(self, releases, current: str) -> None:
        from .. import updater
        from ..updater import Release

        cfg = get_config()
        t = cfg.t
        self._clear()
        releases = list(releases or [])
        latest_rel = next((r for r in releases if not r.prerelease),
                          releases[0] if releases else None)
        latest = latest_rel.version if latest_rel else ""
        if current and not any(r.version == current for r in releases):
            releases.append(Release(tag=current, name=current, body="", url=""))
            releases.sort(key=lambda r: updater._vnums(r.version), reverse=True)

        if not releases:
            self.scroll.setVisible(False)
            self.status.setText(t("version_menu_empty"))
            self.status.setVisible(True)
            self.status.setToolTip("")
            self.retry_btn.setVisible(True)
            self._place()
            return

        self.current_label.setText(f"v{current}" if current else "")
        for rel in releases:
            row = VersionRow(rel, current, latest, self.inner)
            row.chosen.connect(self._choose)
            self.list_layout.addWidget(row)
            self._rows.append(row)
        self.list_layout.addStretch(1)

        rows = len(releases)
        content_h = rows * 44 + max(0, rows - 1) * 4 + 4
        self.scroll.setFixedHeight(min(max(content_h, 48), self.LIST_MAX))
        self.scroll.setVisible(True)
        self.status.setVisible(False)
        self.retry_btn.setVisible(False)
        self._place()

    def _choose(self, release) -> None:
        self.close()
        self.chosen.emit(release)


class VersionChangeDialog(QDialog):
    def __init__(self, current: str, release, rollback: bool = False, parent=None):
        super().__init__(parent)
        cfg = get_config()
        t = cfg.t
        accent_name = cfg.get("accent", "blue")
        accent = theme.accent(accent_name)
        self.release = release
        self.rollback = rollback

        title_text = (t("version_rollback_to", f"v{release.version}") if rollback
                      else t("update_to", f"v{release.version}"))
        self.setWindowTitle(title_text)
        self.setModal(True)
        self.setFixedWidth(520)
        self.setStyleSheet(theme.stylesheet(accent_name))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(10)
        color = theme.WARNING if rollback else accent
        ico = QLabel()
        ico.setPixmap(icons.make_pixmap("download" if rollback else "upload", color, 30))
        head.addWidget(ico)
        box = QVBoxLayout()
        box.setSpacing(2)
        box.addWidget(label(title_text, size=18, bold=True))
        box.addWidget(label(t("update_current", f"v{current}"), obj="Hint"))
        head.addLayout(box)
        head.addStretch(1)
        asset = release.pick_asset()
        size = int(asset.get("size") or 0) if asset else 0
        if size:
            from .. import utils as _utils

            head.addWidget(Badge(f"↓ {_utils.human_size(size)}", theme.TEXT_MUTED))
        if release.prerelease:
            head.addWidget(Badge(t("version_prerelease"), theme.WARNING))
        lay.addLayout(head)

        lay.addWidget(label(t("version_keep_data"), obj="Hint"))

        if release.body:
            notes = QPlainTextEdit(release.body[:2000])
            notes.setReadOnly(True)
            notes.setFixedHeight(150)
            notes.setFont(theme.mono_font(11))
            lay.addWidget(notes)

        row = QHBoxLayout()
        cancel = GhostButton(t("cancel"))
        confirm = PrimaryButton(t("version_rollback") if rollback
                                else t("version_update"))
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(confirm)
        lay.addLayout(row)
        cancel.clicked.connect(self.reject)
        confirm.clicked.connect(self.accept)


class UpdateDialog(QDialog):
    def __init__(self, info, parent=None):
        super().__init__(parent)
        from ..updater import UpdateInfo

        self.info = info
        self.setWindowTitle(get_config().t("update_download"))
        self.setModal(True)
        self.setFixedWidth(520)
        self.setStyleSheet(theme.stylesheet(get_config().get("accent", "blue")))
        t = get_config().t
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(10)
        ico = QLabel()
        ico.setPixmap(icons.make_pixmap("upload", theme.accent(get_config().get("accent")), 30))
        head.addWidget(ico)
        box = QVBoxLayout()
        box.setSpacing(2)
        box.addWidget(label(t("update_to", info.latest.version), size=18, bold=True))
        box.addWidget(label(t("update_current", info.current), obj="Hint"))
        head.addLayout(box)
        head.addStretch(1)
        if info.size:
            from .. import utils as _utils

            head.addWidget(Badge(f"↓ {_utils.human_size(info.size)}", theme.TEXT_MUTED))
        lay.addLayout(head)

        if info.latest.body:
            notes = QPlainTextEdit(info.latest.body[:2000])
            notes.setReadOnly(True)
            notes.setFixedHeight(150)
            notes.setFont(theme.mono_font(11))
            lay.addWidget(notes)

        row = QHBoxLayout()
        later = GhostButton(t("update_skip"))
        dl = PrimaryButton(t("update_download"))
        row.addStretch(1)
        row.addWidget(later)
        row.addWidget(dl)
        lay.addLayout(row)
        later.clicked.connect(self.reject)
        dl.clicked.connect(self.accept)


ABOUT_DEVELOPER = "Forki"
ABOUT_GITHUB = ("Forki404", "Forki303")
ABOUT_BANNED = "Forki303"
ABOUT_TELEGRAM = "https://t.me/Fimple_Launcher"
ABOUT_SUPPORTERS = ("Ńuk0zz",)
ABOUT_SPECIAL_THANKS = ("IHateLogan",)


def _open_url(url: str) -> None:
    try:
        webbrowser.open(url)
    except Exception:
        pass


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        cfg = get_config()
        t = cfg.t
        accent_name = cfg.get("accent", "blue")
        accent = theme.accent(accent_name)
        self.setWindowTitle(t("about"))
        self.setModal(True)
        self.setFixedWidth(570)
        self.setStyleSheet(theme.stylesheet(accent_name))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(14)

        head = QHBoxLayout()
        head.setSpacing(14)
        logo = QLabel()
        logo.setPixmap(appicon.app_pixmap(58, accent))
        logo.setFixedSize(58, 58)
        logo.setAlignment(Qt.AlignCenter)
        head.addWidget(logo, 0, Qt.AlignVCenter)
        title_box = QVBoxLayout()
        title_box.setSpacing(4)
        title_box.addWidget(label(t("app_title"), size=20, bold=True))
        meta = QHBoxLayout()
        meta.setSpacing(8)
        meta.addWidget(Badge(f"v{paths.app_version()}", accent))
        meta.addStretch(1)
        title_box.addLayout(meta)
        head.addLayout(title_box, 1)
        lay.addLayout(head)
        lay.addWidget(_divider())

        dev_card = FlatCard()
        dv = QVBoxLayout(dev_card)
        dv.setContentsMargins(14, 12, 14, 13)
        dv.setSpacing(10)

        dev_head = QHBoxLayout()
        dev_head.setSpacing(8)
        dev_ico = QLabel()
        dev_ico.setPixmap(icons.make_pixmap("user", accent, 18))
        dev_head.addWidget(dev_ico)
        dev_head.addWidget(label(t("about_developer"), obj="SectionTitle"))
        dev_head.addStretch(1)
        dv.addLayout(dev_head)

        dev_row = QHBoxLayout()
        dev_row.setSpacing(8)
        dev_row.addWidget(label(ABOUT_DEVELOPER, size=15, bold=True))
        for username in ABOUT_GITHUB:
            btn = GhostButton(username, icon_name="external")
            btn.setToolTip(f"github.com/{username}")
            btn.clicked.connect(
                lambda _=False, u=username: _open_url(f"https://github.com/{u}"))
            dev_row.addWidget(btn)
            if username == ABOUT_BANNED:
                dev_row.addWidget(label(t("about_banned"), size=11,
                                        color=theme.TEXT_MUTED))
        dev_row.addStretch(1)
        dv.addLayout(dev_row)

        tg = GhostButton(ABOUT_TELEGRAM)
        tg.setObjectName("Accent")
        tg.setToolTip(t("about_telegram"))
        tg.setMinimumHeight(38)
        tg.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        tg.clicked.connect(lambda: _open_url(ABOUT_TELEGRAM))
        dv.addWidget(tg)
        lay.addWidget(dev_card)

        disclaimer = label(t("about_disclaimer"), obj="Hint", wrap=True)
        disclaimer.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(disclaimer)
        love = label(t("about_made_with_love"), size=12, color=theme.TEXT_DIM, wrap=True)
        love.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(love)

        sup_card = FlatCard()
        sv = QVBoxLayout(sup_card)
        sv.setContentsMargins(14, 12, 14, 13)
        sv.setSpacing(10)
        sup_head = QHBoxLayout()
        sup_head.setSpacing(8)
        heart = QLabel()
        heart.setPixmap(icons.make_pixmap("heart", theme.DANGER, 18))
        sup_head.addWidget(heart)
        sup_head.addWidget(label(t("about_supporters"), obj="SectionTitle"))
        sup_head.addStretch(1)
        sv.addLayout(sup_head)
        names = QHBoxLayout()
        names.setSpacing(7)
        for name in ABOUT_SUPPORTERS:
            names.addWidget(Badge(name, accent))
        names.addStretch(1)
        sv.addLayout(names)
        lay.addWidget(sup_card)

        thanks_card = FlatCard()
        tv = QVBoxLayout(thanks_card)
        tv.setContentsMargins(14, 12, 14, 13)
        tv.setSpacing(10)
        thanks_head = QHBoxLayout()
        thanks_head.setSpacing(8)
        thanks_heart = QLabel()
        thanks_heart.setPixmap(icons.make_pixmap("heart", theme.DANGER, 18))
        thanks_head.addWidget(thanks_heart)
        thanks_head.addWidget(label(t("about_special_thanks"), obj="SectionTitle"))
        thanks_head.addStretch(1)
        tv.addLayout(thanks_head)
        thanks_names = QHBoxLayout()
        thanks_names.setSpacing(7)
        for name in ABOUT_SPECIAL_THANKS:
            thanks_names.addWidget(Badge(name, accent))
        thanks_names.addStretch(1)
        tv.addLayout(thanks_names)
        lay.addWidget(thanks_card)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        close = PrimaryButton(t("close"))
        close.setMinimumWidth(110)
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        lay.addLayout(buttons)


def _divider() -> QFrame:
    from .widgets import divider

    return divider()
