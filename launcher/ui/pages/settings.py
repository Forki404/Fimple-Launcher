from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog,
                               QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QScrollArea, QSlider, QVBoxLayout, QWidget)

from ... import accounts as accmod
from ... import java as javamod
from ... import paths, utils
from ...config import ACCENTS, get_config, suggested_ram_mb, total_ram_mb
from .. import dialogs, icons, theme
from ..plugins_section import PluginsSection
from ..widgets import (Avatar, Badge, Card, Chip, ComboBox, ElidedLabel, FlatCard,
                       GhostButton, IconButton, PrimaryButton, RoundCheckBox,
                       label, spacer, toast)


class SettingsPage(QWidget):
    def _scrollbar_css(self, handle_color: Optional[str] = None) -> str:
        radius = 0 if theme.is_minecraft() else 9
        handle = (f"background:{handle_color};" if handle_color
                  else "background:transparent;")
        return ("QScrollBar:vertical{background:transparent;width:11px;"
                "margin:2px;}"
                f"QScrollBar::handle:vertical{{border-radius:{radius}px;"
                f"min-height:30px;{handle}}}"
                "QScrollBar::add-line,QScrollBar::sub-line"
                "{height:0;width:0;border:none;background:transparent;}"
                "QScrollBar::add-page,QScrollBar::sub-page"
                "{background:transparent;}")

    def __init__(self, window):
        super().__init__()
        self.w = window
        self.cfg = get_config()
        self._loading = True
        self._build()
        self._loading = False
        self.load_values()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(14)

        head = QHBoxLayout()
        head.setSpacing(12)
        head_box = QVBoxLayout()
        head_box.setSpacing(3)
        head_box.addWidget(label(self.cfg.t("settings_title"), size=25, bold=True))
        self.subtitle = label("", obj="Hint")
        head_box.addWidget(self.subtitle)
        head.addLayout(head_box)
        head.addStretch(1)
        self.about_btn = GhostButton(self.cfg.t("about"), icon_name="info")
        self.about_btn.setIcon(icons.make_icon(
            "info", theme.accent(self.cfg.get("accent")), 16))
        self.about_btn.setToolTip(self.cfg.t("about"))
        self.about_btn.clicked.connect(self._open_about)
        head.addWidget(self.about_btn, 0, Qt.AlignTop)
        root.addLayout(head)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll = scroll
        inner = QWidget()
        self.lay = QVBoxLayout(inner)
        self.lay.setContentsMargins(0, 0, 10, 0)
        self.lay.setSpacing(14)
        scroll.setWidget(inner)
        root.addWidget(scroll, 1)
        bar = scroll.verticalScrollBar()
        bar.setStyleSheet(self._scrollbar_css())
        self._scrollbar_timer = QTimer(self)
        self._scrollbar_timer.setSingleShot(True)
        self._scrollbar_timer.timeout.connect(self._hide_scrollbar)
        bar.valueChanged.connect(self._flash_scrollbar)

        self._build_accounts()
        self._build_privacy()
        self._build_plugins()
        self._build_memory()
        self._build_behavior()
        self._build_appearance()
        self._build_paths()
        self.plugin_sections_host = QWidget()
        self.plugin_sections_lay = QVBoxLayout(self.plugin_sections_host)
        self.plugin_sections_lay.setContentsMargins(0, 0, 0, 0)
        self.plugin_sections_lay.setSpacing(14)
        self.lay.addWidget(self.plugin_sections_host)
        self.lay.addStretch(1)

    def _flash_scrollbar(self, _value: int) -> None:
        bar = self.scroll.verticalScrollBar()
        accent = theme.accent(self.cfg.get("accent", "blue"))
        shown = self._scrollbar_css(accent) + (
            f"QScrollBar::handle:vertical:hover{{"
            f"background:{theme.mix(accent, theme.HILITE, 0.25)};}}")
        if bar.styleSheet() != shown:
            bar.setStyleSheet(shown)
        self._scrollbar_timer.start(900)

    def _hide_scrollbar(self) -> None:
        bar = self.scroll.verticalScrollBar()
        hidden = self._scrollbar_css()
        if bar.styleSheet() != hidden:
            bar.setStyleSheet(hidden)

    def show_accounts(self) -> None:
        self.scroll.verticalScrollBar().setValue(0)

    def _open_about(self) -> None:
        dialogs.AboutDialog(self).exec()

    def _build_accounts(self):
        card = FlatCard()
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 11, 14, 12)
        v.setSpacing(11)
        head = QHBoxLayout()
        self.accounts_ico = QLabel()
        self.accounts_ico.setPixmap(
            icons.make_pixmap("user", theme.accent(self.cfg.get("accent")), 20))
        head.addWidget(self.accounts_ico)
        head.addWidget(label(self.cfg.t("accounts"), size=15, bold=True))
        head.addStretch(1)
        self.btn_ely = GhostButton("Ely.by")
        self.btn_ely.setIcon(icons.ely_logo_icon(
            16, theme.accent(self.cfg.get("accent"))))
        self.btn_ely.clicked.connect(self._ely_login)
        self.btn_offline = GhostButton(self.cfg.t("add_offline"), icon_name="plus")
        self.btn_offline.clicked.connect(self._add_offline)
        head.addWidget(self.btn_offline)
        head.addWidget(self.btn_ely)
        v.addLayout(head)

        self.accounts_host = QWidget()
        self.accounts_lay = QVBoxLayout(self.accounts_host)
        self.accounts_lay.setContentsMargins(0, 0, 0, 0)
        self.accounts_lay.setSpacing(8)
        v.addWidget(self.accounts_host)
        self.accounts_empty = label(self.cfg.t("no_accounts"), obj="Hint")
        v.addWidget(self.accounts_empty)
        self.lay.addWidget(card)

    def _build_privacy(self):
        card = FlatCard()
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 11, 14, 12)
        v.setSpacing(10)
        head = QHBoxLayout()
        self.privacy_ico = QLabel()
        self.privacy_ico.setPixmap(
            icons.make_pixmap("shield", theme.accent(self.cfg.get("accent")), 20))
        head.addWidget(self.privacy_ico)
        head.addWidget(label(self.cfg.t("sec_privacy"), size=15, bold=True))
        head.addStretch(1)
        v.addLayout(head)
        self.chk_streamer = self._check(v, "streamer_mode", self._save_bool)
        self.chk_streamer.setToolTip(self.cfg.t("streamer_mode_hint"))
        self.lay.addWidget(card)

    def _render_accounts(self):
        while self.accounts_lay.count():
            item = self.accounts_lay.takeAt(0)
            w = item.widget()
            if w:
                w.setParent(None)
                w.deleteLater()
        store = accmod.store()
        accounts = store.all()
        current = store.current()
        self.accounts_empty.setVisible(not accounts)
        for a in accounts:
            self.accounts_lay.addWidget(self._account_row(a, current))

    def _account_row(self, a, current) -> QWidget:
        row = QFrame()
        row.setObjectName("CardFlat")
        h = QHBoxLayout(row)
        h.setContentsMargins(10, 7, 8, 7)
        h.setSpacing(11)
        display_name = self.cfg.mask_text(a.username)
        avatar = Avatar(34)
        avatar.set_name(display_name)
        path = store_avatar(a)
        if path:
            avatar.set_image(path)
        h.addWidget(avatar)
        box = QVBoxLayout()
        box.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(7)
        top.addWidget(label(display_name, size=13, bold=True))
        top.addWidget(Badge("Ely.by" if a.type == "ely" else "offline",
                            theme.SUCCESS if a.type == "ely" else theme.TEXT_MUTED,
                            compact=True))
        top.addStretch(1)
        box.addLayout(top)
        box.addWidget(ElidedLabel(self.cfg.mask_text(a.uuid[:32]), size=11,
                                  color=theme.TEXT_MUTED))
        h.addLayout(box, 1)
        if current and current.id == a.id:
            h.addWidget(Badge("✓", theme.accent(self.cfg.get("accent"))))
        else:
            btn = GhostButton(self.cfg.t("select"))
            btn.setFixedWidth(80)
            btn.clicked.connect(lambda: self._select_account(a))
            h.addWidget(btn)
        rm = IconButton("trash", theme.DANGER, 30)
        rm.clicked.connect(lambda: self._remove_account(a))
        h.addWidget(rm)
        return row

    def _select_account(self, a):
        accmod.store().select(a.id)
        self._render_accounts()
        self.w.refresh_all()
        toast(self, f"{self.cfg.t('accounts')}: {self.cfg.mask_text(a.username)}",
              "success")

    def _remove_account(self, a):
        name = self.cfg.mask_text(a.username)
        if not dialogs.confirm(self, f"{self.cfg.t('delete_instance')}: {name}?",
                               self.cfg.t("accounts")):
            return
        accmod.store().remove(a.id)
        self._render_accounts()
        self.w.refresh_all()

    def _ely_login(self):
        dlg = dialogs.ElyLoginDialog(self)
        if dlg.exec() and dlg.result_account:
            self._render_accounts()
            self.w.refresh_all()
            toast(self, self.cfg.t("ely_success",
                                   self.cfg.mask_text(dlg.result_account.username)),
                  "success")
        else:
            self.w.workers.shutdown()

    def _add_offline(self):
        default = "" if self.cfg.streamer_mode else (self.cfg.get("nickname") or "Player")
        nick = dialogs.text_input(self, self.cfg.t("add_offline"),
                                  self.cfg.t("username"), default)
        if not nick:
            return
        accmod.store().add_offline(nick)
        self._render_accounts()
        self.w.refresh_all()
        toast(self, self.cfg.t("offline_created"), "success")

    def _build_plugins(self):
        self.plugins_section = PluginsSection(self.w)
        self.lay.addWidget(self.plugins_section)

    def _build_memory(self):
        card = FlatCard()
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 11, 14, 12)
        v.setSpacing(12)
        head = QHBoxLayout()
        self.memory_ico = QLabel()
        self.memory_ico.setPixmap(
            icons.make_pixmap("cpu", theme.accent(self.cfg.get("accent")), 20))
        head.addWidget(self.memory_ico)
        head.addWidget(label(self.cfg.t("ram"), size=15, bold=True))
        head.addStretch(1)
        self.ram_value = label("", size=14, bold=True, color=theme.accent(
            self.cfg.get("accent")))
        head.addWidget(self.ram_value)
        v.addLayout(head)

        self.auto_ram = RoundCheckBox(self.cfg.t("ram_auto"))
        self.auto_ram.stateChanged.connect(self._on_auto_ram)
        v.addWidget(self.auto_ram)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setMinimumHeight(24)
        total = total_ram_mb()
        self.slider.setRange(512, max(2048, total))
        self.slider.setSingleStep(256)
        self.slider.setPageStep(512)
        self.slider.valueChanged.connect(self._on_ram)
        v.addWidget(self.slider)

        self.ram_info = label(self.cfg.t("ram_total", utils.human_size(total * 1024 * 1024)),
                              obj="Hint")
        v.addWidget(self.ram_info)

        presets = QHBoxLayout()
        presets.setSpacing(7)
        self.ram_group = QButtonGroup(self)
        self.ram_group.setExclusive(True)
        for mb in (1024, 2048, 3072, 4096, 6144, 8192, 12288, 16384):
            if mb > total:
                continue
            c = Chip(f"{mb // 1024}G" if mb >= 1024 else f"{mb}M")
            c.setProperty("ram_mb", mb)
            c.clicked.connect(lambda _=False, m=mb: self._set_ram(m))
            self.ram_group.addButton(c)
            presets.addWidget(c)
        presets.addStretch(1)
        v.addLayout(presets)
        self.lay.addWidget(card)

    def _sync_ram_chips(self) -> None:
        value = int(self.slider.value())
        for btn in self.ram_group.buttons():
            mb = int(btn.property("ram_mb") or 0)
            btn.setChecked(not self.auto_ram.isChecked() and mb == value)

    def _on_auto_ram(self, state: int):
        if self._loading:
            return
        auto = bool(state)
        self.cfg.set("auto_ram", auto)
        if auto:
            self._apply_auto_ram()
        else:
            self.cfg.set("ram", int(self.slider.value()))
            self.slider.setEnabled(True)
        self.cfg.save()
        self._sync_ram_chips()
        self.w.refresh_all()

    def _apply_auto_ram(self) -> None:
        mb = int(suggested_ram_mb())
        mb = max(self.slider.minimum(), min(self.slider.maximum(), mb))
        self.cfg.set("ram", mb)
        self.slider.blockSignals(True)
        self.slider.setValue(mb)
        self.slider.blockSignals(False)
        self.slider.setEnabled(False)
        self._update_ram_label(mb)

    def _on_ram(self, value: int):
        if self._loading:
            return
        self.cfg.set("ram", int(value))
        self.cfg.save()
        self._update_ram_label(int(value))
        self._sync_ram_chips()
        self.w.refresh_all()

    def _set_ram(self, mb: int):
        self.auto_ram.setChecked(False)
        self.slider.setValue(mb)

    def _update_ram_label(self, mb: int):
        text = f"{mb // 1024} ГБ" if mb >= 1024 else f"{mb} МБ"
        self.ram_value.setText(text)
        try:
            self.ram_value.setStyleSheet(
                f"color:{theme.accent(self.cfg.get('accent'))};background:transparent;"
                "font-weight:700;")
        except Exception:
            pass

    def _build_behavior(self):
        card = FlatCard()
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 11, 14, 12)
        v.setSpacing(10)
        head = QHBoxLayout()
        self.behavior_ico = QLabel()
        self.behavior_ico.setPixmap(
            icons.make_pixmap("sliders", theme.accent(self.cfg.get("accent")), 20))
        head.addWidget(self.behavior_ico)
        head.addWidget(label(self.cfg.t("sec_behavior"), size=15, bold=True))
        head.addStretch(1)
        v.addLayout(head)

        self.chk_hide_console = self._check(v, "close_console", self._save_bool)
        self.chk_minimize = self._check(v, "minimize_on_launch", self._save_bool)
        self.chk_auto_play = self._check(v, "auto_play", self._save_bool)
        self.chk_updates = self._check(v, "check_updates", self._save_bool)
        self.chk_java = self._check(v, "check_java", self._save_bool)
        self.lay.addWidget(card)

    def _check(self, layout: QVBoxLayout, key: str, slot) -> QCheckBox:
        box = RoundCheckBox(get_config().t(key))
        box.stateChanged.connect(lambda _s, k=key, b=box: slot(k, b.isChecked()))
        layout.addWidget(box)
        return box

    def _save_bool(self, key: str, value: bool) -> None:
        if self._loading:
            return
        self.cfg.set(key, value)
        self.cfg.save()
        if key == "streamer_mode":
            self._render_accounts()
            self.w.refresh_all()

    def _build_appearance(self):
        card = FlatCard()
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 11, 14, 12)
        v.setSpacing(12)
        head = QHBoxLayout()
        self.appearance_ico = QLabel()
        self.appearance_ico.setPixmap(
            icons.make_pixmap("palette", theme.accent(self.cfg.get("accent")), 20))
        head.addWidget(self.appearance_ico)
        head.addWidget(label(self.cfg.t("sec_appearance"), size=15, bold=True))
        head.addStretch(1)
        v.addLayout(head)

        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(label(self.cfg.t("language"), obj="Dim"))
        self.lang_combo = ComboBox()
        self.lang_combo.addItem("Русский", "ru")
        self.lang_combo.addItem("English", "en")
        self.lang_combo.setCursor(Qt.PointingHandCursor)
        self.lang_combo.currentIndexChanged.connect(self._on_lang)
        row.addWidget(self.lang_combo)
        row.addStretch(1)
        v.addLayout(row)

        v.addWidget(label(self.cfg.t("accent"), obj="Dim"))
        colors = QHBoxLayout()
        colors.setSpacing(9)
        self.accent_buttons: dict = {}
        for name, hexc in ACCENTS.items():
            btn = IconButton("check", hexc, 30)
            btn.setFixedSize(30, 30)
            btn.clicked.connect(lambda _=False, n=name: self._set_accent(n))
            btn.setToolTip(hexc)
            self.accent_buttons[name] = btn
            colors.addWidget(btn)
        self.accent_custom_btn = IconButton("palette", "#ffffff", 30)
        self.accent_custom_btn.setFixedSize(30, 30)
        self.accent_custom_btn.setToolTip(self.cfg.t("accent_custom_hint"))
        self.accent_custom_btn.setAccessibleName(self.cfg.t("accent_custom"))
        self.accent_custom_btn.clicked.connect(self._pick_custom_accent)
        colors.addWidget(self.accent_custom_btn)

        self.accent_hex = QLineEdit()
        self.accent_hex.setObjectName("AccentHex")
        self.accent_hex.setFixedWidth(112)
        self.accent_hex.setPlaceholderText("#FF6B35")
        self.accent_hex.setFont(theme.mono_font(12))
        self.accent_hex.setToolTip(self.cfg.t("accent_hex_hint"))
        self.accent_hex.setAccessibleName("HEX")
        self.accent_hex.editingFinished.connect(self._apply_hex_accent)
        colors.addWidget(self.accent_hex)
        colors.addStretch(1)
        v.addLayout(colors)
        self.accent_hex_error = label("", size=11, color=theme.DANGER)
        self.accent_hex_error.hide()
        v.addWidget(self.accent_hex_error)
        self._paint_accents()

        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(label(self.cfg.t("theme"), obj="Dim"))
        self.theme_combo = ComboBox()
        self.theme_combo.setCursor(Qt.PointingHandCursor)
        self.theme_combo.setMinimumWidth(200)
        for name, key in (
                (theme.THEME_FIMPLE, "theme_fimple"),
                (theme.THEME_MINECRAFT, "theme_minecraft"),
                (theme.THEME_MINECRAFT_DARK, "theme_minecraft_dark")):
            self.theme_combo.addItem(self.cfg.t(key), name)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_combo)
        row.addWidget(self.theme_combo)
        row.addStretch(1)
        v.addLayout(row)

        self.jvm_edit = QLineEdit()
        self.jvm_edit.setPlaceholderText("-XX:+UseZGC -Xss1M")
        self.jvm_edit.textChanged.connect(self._on_jvm)
        v.addWidget(label(self.cfg.t("jvm_args"), obj="Dim"))
        v.addWidget(self.jvm_edit)
        self.lay.addWidget(card)

    def _on_lang(self, idx: int):
        lang = self.lang_combo.itemData(idx)
        if lang and lang != self.cfg.lang:
            self.cfg.set("language", lang)
            self.cfg.save()
            self.w.retranslate()

    def _paint_accents(self) -> None:
        current_hex = theme.accent(self.cfg.get("accent"))
        picked_preset = next((name for name, hexc in ACCENTS.items()
                              if hexc.lower() == current_hex), None)
        minecraft = theme.is_minecraft()
        for name, hexc in ACCENTS.items():
            btn = self.accent_buttons.get(name)
            if btn is None:
                continue
            picked = name == picked_preset
            btn.set_color(theme.on_accent(hexc) if picked else hexc)
            if minecraft:
                if picked:
                    btn.setStyleSheet(
                        f"QPushButton{{background:{hexc};border-radius:0px;"
                        f"border:2px solid {theme.HILITE};"
                        f"border-right-color:{theme.SHADOW};"
                        f"border-bottom-color:{theme.SHADOW};}}")
                else:
                    btn.setStyleSheet(
                        f"QPushButton{{background:{hexc};border-radius:0px;"
                        f"border:2px solid {theme.SHADOW};"
                        f"border-top-color:{theme.HILITE};"
                        f"border-left-color:{theme.HILITE};}}")
            else:
                btn.setStyleSheet(
                    f"QPushButton{{background:{hexc};border-radius:15px;"
                    f"border:2px solid {'#ffffff' if picked else 'transparent'};}}")

        custom_picked = picked_preset is None
        if custom_picked:
            self.accent_custom_btn.setIcon(
                icons.make_icon("check", theme.on_accent(current_hex), 16))
            if minecraft:
                self.accent_custom_btn.setStyleSheet(
                    f"QPushButton{{background:{current_hex};border-radius:0px;"
                    f"border:2px solid {theme.HILITE};"
                    f"border-right-color:{theme.SHADOW};"
                    f"border-bottom-color:{theme.SHADOW};}}")
            else:
                self.accent_custom_btn.setStyleSheet(
                    f"QPushButton{{background:{current_hex};border-radius:15px;"
                    "border:2px solid #ffffff;}")
        else:
            self.accent_custom_btn.setIcon(icons.make_icon("palette", "#ffffff", 16))
            if minecraft:
                self.accent_custom_btn.setStyleSheet(
                    "QPushButton{background:qlineargradient(x1:0, y1:0, x2:1, y2:1,"
                    "stop:0 #ff5f6d, stop:0.25 #f59e0b, stop:0.5 #22c55e,"
                    "stop:0.75 #3b82f6, stop:1 #a855f7);border-radius:0px;"
                    f"border:2px solid {theme.SHADOW};"
                    f"border-top-color:{theme.HILITE};"
                    f"border-left-color:{theme.HILITE};}}")
            else:
                self.accent_custom_btn.setStyleSheet(
                    "QPushButton{background:qlineargradient(x1:0, y1:0, x2:1, y2:1,"
                    "stop:0 #ff5f6d, stop:0.25 #f59e0b, stop:0.5 #22c55e,"
                    "stop:0.75 #3b82f6, stop:1 #a855f7);border-radius:15px;"
                    "border:2px solid transparent;}")
        self._sync_accent_hex(current_hex)
        self._set_accent_hex_invalid(False)

    def _sync_accent_hex(self, color: str) -> None:
        if not hasattr(self, "accent_hex"):
            return
        text = color.upper()
        if self.accent_hex.text() != text:
            self.accent_hex.setText(text)

    def _set_accent_hex_invalid(self, invalid: bool) -> None:
        if not hasattr(self, "accent_hex"):
            return
        if bool(self.accent_hex.property("invalid")) != invalid:
            self.accent_hex.setProperty("invalid", invalid)
            style = self.accent_hex.style()
            style.unpolish(self.accent_hex)
            style.polish(self.accent_hex)
            self.accent_hex.update()
        self.accent_hex_error.setText(self.cfg.t("accent_hex_invalid") if invalid else "")
        self.accent_hex_error.setVisible(invalid)

    def _apply_hex_accent(self) -> None:
        if self._loading:
            return
        color = theme.normalize_hex(self.accent_hex.text())
        if color is None:
            self._set_accent_hex_invalid(True)
            return
        self._set_accent(color)

    def _pick_custom_accent(self) -> None:
        dlg = QColorDialog(QColor(theme.accent(self.cfg.get("accent"))), self)
        dlg.setWindowTitle(self.cfg.t("accent_color_dialog"))
        dlg.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
        dlg.setStyleSheet(theme.stylesheet(self.cfg.get("accent")))
        if dlg.exec() == QDialog.DialogCode.Accepted:
            color = dlg.selectedColor()
            if color.isValid():
                self._set_accent(color.name())
        dlg.deleteLater()

    def _sync_theme_combo(self) -> None:
        current = self.cfg.get("theme", theme.THEME_FIMPLE)
        if current not in theme.THEMES:
            current = theme.THEME_FIMPLE
        idx = self.theme_combo.findData(current)
        if idx >= 0 and self.theme_combo.currentIndex() != idx:
            self.theme_combo.blockSignals(True)
            self.theme_combo.setCurrentIndex(idx)
            self.theme_combo.blockSignals(False)

    def _on_theme_combo(self, idx: int) -> None:
        if self._loading:
            return
        name = self.theme_combo.itemData(idx)
        if name:
            self._set_theme(name)

    def _set_theme(self, name: str) -> None:
        if self._loading or name not in theme.THEMES:
            return
        current = self.cfg.get("theme", theme.THEME_FIMPLE)
        if name == current and theme.current_theme() == name:
            self._sync_theme_combo()
            return
        self.cfg.set("theme", name)
        self.cfg.save()
        theme.set_theme(name)
        self.w.apply_theme(rebuild=True)
        toast(self, f"{self.cfg.t('theme')}: {self.cfg.t('theme_' + name)}",
              "success")

    def _set_accent(self, value: str):
        if value not in ACCENTS:
            color = theme.normalize_hex(value)
            if color is None:
                return
            value = next((name for name, hexc in ACCENTS.items()
                          if hexc.lower() == color), color)
        self.cfg.set("accent", value)
        self.cfg.save()
        self._paint_accents()
        self.w.apply_theme()
        self.w.refresh_all()
        toast(self, f"{self.cfg.t('accent')}: {theme.accent(value).upper()}", "success")

    def refresh_accent(self) -> None:
        self.cfg = get_config()
        accent = theme.accent(self.cfg.get("accent", "blue"))
        for label_widget, glyph in (
                (self.accounts_ico, "user"),
                (self.privacy_ico, "shield"),
                (self.memory_ico, "cpu"),
                (self.behavior_ico, "sliders"),
                (self.appearance_ico, "palette"),
                (self.paths_ico, "folder")):
            label_widget.setPixmap(icons.make_pixmap(glyph, accent, 20))
        self.about_btn.setIcon(icons.make_icon("info", accent, 16))
        self.btn_ely.setIcon(icons.ely_logo_icon(16, accent))
        self.ram_value.setStyleSheet(
            f"color:{accent};background:transparent;font-weight:700;")
        self._paint_accents()
        self._render_accounts()

    def _on_jvm(self, text: str):
        if self._loading:
            return
        self.cfg.set("jvm_args", text)
        self.cfg.save()

    def _build_paths(self):
        card = FlatCard()
        v = QVBoxLayout(card)
        v.setContentsMargins(14, 11, 14, 12)
        v.setSpacing(10)
        head = QHBoxLayout()
        self.paths_ico = QLabel()
        self.paths_ico.setPixmap(
            icons.make_pixmap("folder", theme.accent(self.cfg.get("accent")), 20))
        head.addWidget(self.paths_ico)
        head.addWidget(label(self.cfg.t("sec_paths"), size=15, bold=True))
        head.addStretch(1)
        v.addLayout(head)
        row = QHBoxLayout()
        row.setSpacing(8)
        b1 = GhostButton(self.cfg.t("open_folder"), icon_name="folder")
        b1.clicked.connect(lambda: utils.open_path(paths.data_dir()))
        b2 = GhostButton(self.cfg.t("logs_open"), icon_name="terminal")
        b2.clicked.connect(lambda: utils.open_path(paths.logs_dir()))
        b3 = GhostButton(self.cfg.t("clear"), icon_name="trash")
        b3.clicked.connect(self._reset)
        for b in (b1, b2, b3):
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        self.paths_label = ElidedLabel(str(paths.base_dir()), size=12,
                                       color=theme.TEXT_MUTED)
        self.paths_label.setToolTip(str(paths.base_dir()))
        v.addWidget(self.paths_label)
        self.lay.addWidget(card)

    def _reset(self):
        if not dialogs.confirm(self, self.cfg.t("reset_confirm"),
                               self.cfg.t("clear")):
            return
        import shutil

        for folder in ("versions", "assets", "libraries"):
            p = paths.data_dir() / folder
            if p.exists():
                shutil.rmtree(p, ignore_errors=True)
        self.cfg.reset()
        toast(self, self.cfg.t("cleared"), "success")
        self.w.restart()

    def load_values(self):
        cfg = get_config()
        self._loading = True
        auto = bool(cfg.get("auto_ram", True))
        self.auto_ram.setChecked(auto)
        self.slider.setEnabled(not auto)
        ram_mb = int(suggested_ram_mb() if auto
                     else (cfg.get("ram") or suggested_ram_mb()))
        ram_mb = max(self.slider.minimum(), min(self.slider.maximum(), ram_mb))
        self.slider.blockSignals(True)
        self.slider.setValue(ram_mb)
        self.slider.blockSignals(False)
        self._update_ram_label(ram_mb)
        self._sync_ram_chips()

        self.chk_hide_console.setChecked(bool(cfg.get("hide_console", True)))
        self.chk_minimize.setChecked(bool(cfg.get("minimize_on_launch", True)))
        self.chk_auto_play.setChecked(bool(cfg.get("auto_play", False)))
        self.chk_updates.setChecked(bool(cfg.get("check_updates", True)))
        self.chk_java.setChecked(bool(cfg.get("check_java", True)))
        self.chk_streamer.setChecked(bool(cfg.get("streamer_mode", False)))

        idx = self.lang_combo.findData(cfg.lang)
        if idx >= 0:
            self.lang_combo.setCurrentIndex(idx)
        self._sync_theme_combo()
        self.jvm_edit.setText(cfg.get("jvm_args") or "")
        self._loading = False
        self._paint_accents()
        self._render_accounts()
        self.subtitle.setText(f"v{paths.app_version()}")

    def refresh(self):
        self.cfg = get_config()
        self.load_values()
        if hasattr(self, "plugins_section"):
            self.plugins_section.refresh()


def store_avatar(a):
    return accmod.store().avatar_path(a)
