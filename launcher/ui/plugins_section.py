from __future__ import annotations

import webbrowser
from pathlib import Path
from typing import List

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QTabWidget,
                               QVBoxLayout, QWidget)

from .. import paths, plugins as plugin_core, utils
from ..config import get_config
from . import dialogs, icons, theme
from .widgets import (Badge, ElidedLabel, FlatCard, GhostButton, IconButton,
                      PrimaryButton, ScrollArea, SearchBox, ToggleSwitch,
                      developer_badge, label, toast)


class _NameLabel(ElidedLabel):
    def sizeHint(self) -> QSize:
        fm = QFontMetrics(self.font())
        return QSize(fm.horizontalAdvance(self.full_text()) + 2,
                     super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:
        return QSize(0, super().minimumSizeHint().height())


class PluginsSection(FlatCard):
    def __init__(self, window):
        super().__init__()
        self.w = window
        self.cfg = get_config()
        self.manager = getattr(window, "plugins", None)
        self._catalog_entries: List[plugin_core.CatalogEntry] = []
        self._catalog_loaded = False
        self._catalog_loading = False
        self._catalog_error = ""
        self._catalog_source = ""
        self._catalog_worker = None
        self._install_worker = None
        self._installing_id = ""
        self._query = ""
        self._build()
        self.render_installed()
        self.render_catalog()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 11, 14, 12)
        root.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(9)
        self.head_ico = QLabel()
        self.head_ico.setPixmap(
            icons.make_pixmap("puzzle", theme.accent(self.cfg.get("accent")), 20))
        head.addWidget(self.head_ico)
        head.addWidget(label(self.cfg.t("plugins_title"), size=15, bold=True))
        head.addStretch(1)
        root.addLayout(head)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setMinimumHeight(340)
        self.tab_installed = QWidget()
        self.tab_catalog = QWidget()
        self.tab_mine = QWidget()
        self.tabs.addTab(self.tab_installed, self.cfg.t("plugins_tab_installed"))
        self.tabs.addTab(self.tab_catalog, self.cfg.t("plugins_tab_catalog"))
        self.tabs.addTab(self.tab_mine, self.cfg.t("plugins_tab_mine"))
        self.tabs.currentChanged.connect(self._on_tab_changed)
        root.addWidget(self.tabs)

        self._build_installed()
        self._build_catalog()
        self._build_mine()

    def _build_installed(self) -> None:
        lay = QVBoxLayout(self.tab_installed)
        lay.setContentsMargins(10, 10, 6, 8)
        lay.setSpacing(8)

        self.installed_host = QWidget()
        self.installed_list = QVBoxLayout(self.installed_host)
        self.installed_list.setContentsMargins(0, 0, 0, 0)
        self.installed_list.setSpacing(8)
        self.installed_scroll = ScrollArea()
        self.installed_scroll.setWidget(self.installed_host)
        lay.addWidget(self.installed_scroll, 1)

        self.installed_empty = QWidget()
        el = QVBoxLayout(self.installed_empty)
        el.setAlignment(Qt.AlignCenter)
        el.setSpacing(8)
        e_ico = QLabel()
        e_ico.setPixmap(icons.make_pixmap("puzzle", theme.TEXT_MUTED, 44))
        e_ico.setAlignment(Qt.AlignCenter)
        el.addWidget(e_ico)
        e_title = label(self.cfg.t("plugins_empty_installed"), size=14, bold=True)
        e_title.setAlignment(Qt.AlignCenter)
        el.addWidget(e_title)
        e_hint = label(self.cfg.t("plugins_empty_installed_hint"), size=12,
                       color=theme.TEXT_MUTED, wrap=True)
        e_hint.setAlignment(Qt.AlignCenter)
        e_hint.setMaximumWidth(430)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(e_hint)
        row.addStretch(1)
        el.addLayout(row)
        lay.addWidget(self.installed_empty, 1)

    def render_installed(self) -> None:
        self._clear_layout(self.installed_list)
        if self.manager is None:
            self.installed_scroll.setVisible(False)
            self.installed_empty.setVisible(True)
            return
        installed = self.manager.list_installed()
        self.installed_scroll.setVisible(bool(installed))
        self.installed_empty.setVisible(not installed)
        if not installed:
            return
        for plugin in installed:
            row = self._installed_row(plugin)
            self.installed_list.addWidget(row)
            self.installed_list.setAlignment(row, Qt.AlignTop)
        self.installed_list.addStretch(1)

    def _trust_badge(self, verified: bool) -> QWidget:
        if verified:
            mark = QLabel()
            mark.setPixmap(icons.make_pixmap("verified", theme.SUCCESS, 16))
            mark.setFixedSize(16, 16)
            mark.setAlignment(Qt.AlignCenter)
            mark.setToolTip(self.cfg.t("plugins_verified"))
            mark.setAccessibleName(self.cfg.t("plugins_verified"))
            return mark
        return Badge(self.cfg.t("plugins_third_party"), theme.WARNING)

    def _meta_text(self, author: str, version: str) -> str:
        return (f"{self.cfg.t('plugins_author')}: {author or '—'} · "
                f"{self.cfg.t('version')}: {version or '—'}")

    def _meta_widget(self, author: str, version: str) -> QWidget:
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        author_label = label(f"{self.cfg.t('plugins_author')}: {author or '—'}",
                             size=11, color=theme.TEXT_MUTED)
        lay.addWidget(author_label)
        badge = developer_badge(author)
        if badge is not None:
            lay.addWidget(badge, 0, Qt.AlignVCenter)
        version_label = label(f"· {self.cfg.t('version')}: {version or '—'}",
                              size=11, color=theme.TEXT_MUTED)
        lay.addWidget(version_label)
        lay.addStretch(1)

        tip = self._meta_text(author, version)
        for widget in (row, author_label, version_label):
            widget.setToolTip(tip)
        return row

    def _installed_row(self, plugin: plugin_core.InstalledPlugin) -> QWidget:
        manifest = plugin.manifest
        row = FlatCard()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(12, 10, 10, 10)
        lay.setSpacing(12)

        ico = QLabel()
        color = theme.accent(self.cfg.get("accent")) if plugin.enabled else theme.TEXT_MUTED
        ico.setPixmap(icons.make_pixmap("puzzle", color, 20))
        lay.addWidget(ico, 0, Qt.AlignTop)

        info = QVBoxLayout()
        info.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(7)
        top.addWidget(_NameLabel(manifest.name, size=13, bold=True))
        top.addWidget(self._trust_badge(plugin.verified))
        top.addStretch(1)
        info.addLayout(top)

        info.addWidget(self._meta_widget(manifest.author, manifest.version))

        description = manifest.description or self.cfg.t("plugins_description_missing")
        desc = label(description, size=12, color=theme.TEXT_DIM, wrap=True)
        desc.setToolTip(description)
        info.addWidget(desc)

        if plugin.last_error:
            err = label(self.cfg.t("plugins_load_error", plugin.last_error),
                        size=11, color=theme.DANGER, wrap=True)
            info.addWidget(err)
        lay.addLayout(info, 1)

        switch_tip = self.cfg.t("disable") if plugin.enabled else self.cfg.t("enable")
        toggle = ToggleSwitch(plugin.enabled, tip=switch_tip)
        toggle.setAccessibleName(f"{switch_tip}: {manifest.name}")
        toggle.toggled.connect(lambda _=False, p=plugin: self._toggle_plugin(p))
        lay.addWidget(toggle, 0, Qt.AlignVCenter)

        remove = IconButton("trash", theme.DANGER, 30,
                            tip=self.cfg.t("delete_instance"))
        remove.clicked.connect(lambda _=False, p=plugin: self._delete_plugin(p))
        lay.addWidget(remove, 0, Qt.AlignVCenter)
        return row

    def _toggle_plugin(self, plugin: plugin_core.InstalledPlugin) -> None:
        if self.manager is None:
            return
        plugin_id = plugin.manifest.id
        turning_on = not plugin.enabled
        try:
            self.manager.set_enabled(plugin_id, turning_on)
        except Exception as exc:
            dialogs.error(self, str(exc), self.cfg.t("error"))
            self.refresh_from_manager()
            return
        if turning_on:
            error = self.manager.get_error(plugin_id)
            if error:
                toast(self, self.cfg.t("plugins_load_error", error), "error", 5000)
            else:
                toast(self, self.cfg.t("plugins_enabled_toast", plugin.manifest.name),
                      "success")
        else:
            toast(self, self.cfg.t("plugins_disabled_toast", plugin.manifest.name),
                  "info")
        self.refresh_from_manager()

    def _delete_plugin(self, plugin: plugin_core.InstalledPlugin) -> None:
        if self.manager is None:
            return
        name = plugin.manifest.name
        if not dialogs.confirm(
                self, self.cfg.t("plugins_delete_confirm", name),
                self.cfg.t("plugins_title"),
                yes_text=self.cfg.t("delete_instance"),
                no_text=self.cfg.t("cancel")):
            return
        try:
            self.manager.uninstall_plugin(plugin.manifest.id)
        except Exception as exc:
            dialogs.error(self, str(exc), self.cfg.t("error"))
            return
        toast(self, self.cfg.t("plugins_deleted", name), "success")
        self.refresh_from_manager()

    def _build_catalog(self) -> None:
        lay = QVBoxLayout(self.tab_catalog)
        lay.setContentsMargins(10, 10, 6, 8)
        lay.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.catalog_search = SearchBox(self.cfg.t("plugins_catalog_search"))
        self.catalog_search.textChanged.connect(self._on_catalog_search)
        top.addWidget(self.catalog_search, 1)
        self.catalog_refresh_btn = GhostButton(self.cfg.t("refresh"),
                                                icon_name="refresh")
        self.catalog_refresh_btn.clicked.connect(lambda: self.load_catalog(force=True))
        top.addWidget(self.catalog_refresh_btn)
        lay.addLayout(top)

        self.catalog_status = ElidedLabel("", size=12, color=theme.TEXT_MUTED)
        lay.addWidget(self.catalog_status)

        self.catalog_host = QWidget()
        self.catalog_list = QVBoxLayout(self.catalog_host)
        self.catalog_list.setContentsMargins(0, 0, 0, 0)
        self.catalog_list.setSpacing(8)
        self.catalog_scroll = ScrollArea()
        self.catalog_scroll.setWidget(self.catalog_host)
        lay.addWidget(self.catalog_scroll, 1)

        self.catalog_empty = QWidget()
        el = QVBoxLayout(self.catalog_empty)
        el.setAlignment(Qt.AlignCenter)
        el.setSpacing(8)
        e_ico = QLabel()
        e_ico.setPixmap(icons.make_pixmap("globe", theme.TEXT_MUTED, 42))
        e_ico.setAlignment(Qt.AlignCenter)
        el.addWidget(e_ico)
        self.catalog_empty_label = label("", size=12, color=theme.TEXT_MUTED, wrap=True)
        self.catalog_empty_label.setAlignment(Qt.AlignCenter)
        self.catalog_empty_label.setMaximumWidth(460)
        erow = QHBoxLayout()
        erow.addStretch(1)
        erow.addWidget(self.catalog_empty_label)
        erow.addStretch(1)
        el.addLayout(erow)
        lay.addWidget(self.catalog_empty, 1)

    def _filtered_catalog(self) -> List[plugin_core.CatalogEntry]:
        if not self._query:
            return list(self._catalog_entries)
        q = self._query.lower()
        return [
            e for e in self._catalog_entries
            if q in e.name.lower() or q in e.author.lower()
            or q in e.description.lower() or q in e.id.lower()
        ]

    def render_catalog(self) -> None:
        self._clear_layout(self.catalog_list)
        entries = self._filtered_catalog()
        source_hint = ""
        if self._catalog_source == "cache":
            source_hint = self.cfg.t("plugins_catalog_source_cache")
        elif self._catalog_source == "bundled":
            source_hint = self.cfg.t("plugins_catalog_source_bundled")

        if self._catalog_loading:
            self.catalog_scroll.setVisible(False)
            self.catalog_empty.setVisible(True)
            self.catalog_empty_label.setText(self.cfg.t("plugins_catalog_loading"))
            self.catalog_status.setText("")
            return
        if self._catalog_error and not self._catalog_entries:
            self.catalog_scroll.setVisible(False)
            self.catalog_empty.setVisible(True)
            self.catalog_empty_label.setText(
                f"{self.cfg.t('plugins_catalog_error')}:\n{self._catalog_error}")
            self.catalog_status.setText("")
            return
        if not self._catalog_entries:
            self.catalog_scroll.setVisible(False)
            self.catalog_empty.setVisible(True)
            self.catalog_empty_label.setText(self.cfg.t("plugins_empty_catalog"))
            self.catalog_status.setText(source_hint)
            return
        if not entries:
            self.catalog_scroll.setVisible(False)
            self.catalog_empty.setVisible(True)
            self.catalog_empty_label.setText(self.cfg.t("empty_search"))
            self.catalog_status.setText("")
            return

        self.catalog_scroll.setVisible(True)
        self.catalog_empty.setVisible(False)
        count_text = self.cfg.t("search_results", len(entries))
        self.catalog_status.setText(
            f"{count_text} · {source_hint}" if source_hint else count_text)
        for entry in entries:
            row = self._catalog_row(entry)
            self.catalog_list.addWidget(row)
            self.catalog_list.setAlignment(row, Qt.AlignTop)
        self.catalog_list.addStretch(1)

    def _catalog_row(self, entry: plugin_core.CatalogEntry) -> QWidget:
        row = FlatCard()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(12, 10, 10, 10)
        lay.setSpacing(12)

        ico = QLabel()
        ico.setPixmap(icons.make_pixmap("puzzle",
                                        theme.accent(self.cfg.get("accent")), 20))
        lay.addWidget(ico, 0, Qt.AlignTop)

        info = QVBoxLayout()
        info.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(7)
        top.addWidget(_NameLabel(entry.name, size=13, bold=True))
        top.addWidget(self._trust_badge(True))
        top.addStretch(1)
        info.addLayout(top)

        info.addWidget(self._meta_widget(entry.author, entry.version))

        description = entry.description or self.cfg.t("plugins_description_missing")
        desc = label(description, size=12, color=theme.TEXT_DIM, wrap=True)
        desc.setToolTip(description)
        info.addWidget(desc)
        lay.addLayout(info, 1)

        installed = self.manager.get_installed(entry.id) if self.manager is not None else None
        if self._installing_id == entry.id:
            button = GhostButton(self.cfg.t("downloading") + "…")
            button.setEnabled(False)
            button.setFixedWidth(126)
        elif (installed is not None and installed.verified
              and installed.manifest.version == entry.version):
            button = GhostButton(self.cfg.t("installed"))
            button.setEnabled(False)
            button.setFixedWidth(126)
        else:
            text = self.cfg.t("plugins_update") if installed is not None else self.cfg.t("install")
            button = PrimaryButton(text)
            button.setFixedWidth(126)
            button.set_accent_icon("download", 15)
            button.clicked.connect(lambda _=False, e=entry: self._install_catalog(e))
        lay.addWidget(button, 0, Qt.AlignVCenter)

        if entry.homepage:
            link = IconButton("external", theme.TEXT_MUTED, 30, tip=entry.homepage)
            link.clicked.connect(lambda _=False, url=entry.homepage: webbrowser.open(url))
            lay.addWidget(link, 0, Qt.AlignVCenter)
        return row

    def _on_catalog_search(self, text: str) -> None:
        self._query = text.strip()
        self.render_catalog()

    def _on_tab_changed(self, index: int) -> None:
        if index == 1 and not self._catalog_loaded and not self._catalog_loading:
            self.load_catalog()

    def load_catalog(self, force: bool = False) -> None:
        from ..workers import background, is_alive

        if is_alive(self._catalog_worker):
            return
        if not force and self._catalog_loaded:
            return
        self._catalog_loading = True
        self._catalog_error = ""
        self.render_catalog()
        self._catalog_worker = background(
            plugin_core.fetch_catalog,
            on_result=self._catalog_ready,
            on_error=self._catalog_failed,
            on_finish=self._catalog_finished,
            parent=self,
        )

    def _catalog_ready(self, result: plugin_core.CatalogResult) -> None:
        self._catalog_entries = list(getattr(result, "entries", []) or [])
        self._catalog_source = str(getattr(result, "source", "") or "")
        self._catalog_error = str(getattr(result, "error", "") or "")
        self._catalog_loaded = True
        self._catalog_loading = False
        self.render_catalog()

    def _catalog_failed(self, error: str) -> None:
        self._catalog_loading = False
        self._catalog_loaded = True
        self._catalog_error = str(error)
        self.render_catalog()

    def _catalog_finished(self) -> None:
        self._catalog_worker = None

    def _install_catalog(self, entry: plugin_core.CatalogEntry) -> None:
        if self.manager is None:
            return
        if self._installing_id:
            toast(self, self.cfg.t("plugins_busy"), "warning", 1800)
            return
        installed = self.manager.get_installed(entry.id)
        if installed is not None:
            if not dialogs.confirm(
                    self,
                    self.cfg.t("plugins_replace_confirm", installed.manifest.name),
                    self.cfg.t("plugins_title"),
                    yes_text=self.cfg.t("plugins_replace"),
                    no_text=self.cfg.t("cancel")):
                return
        self._installing_id = entry.id
        self.render_catalog()
        from ..workers import background

        self._install_worker = background(
            lambda ctx: plugin_core.download_catalog_archive(entry),
            on_result=lambda data, e=entry: self._catalog_archive_ready(e, data),
            on_error=self._catalog_install_error,
            on_finish=self._catalog_install_finished,
            parent=self,
        )

    def _catalog_archive_ready(self, entry: plugin_core.CatalogEntry, data: bytes) -> None:
        if self.manager is None:
            return
        try:
            plugin = self.manager.install_catalog_archive(entry, data, replace=True)
        except Exception as exc:
            dialogs.error(self, str(exc), self.cfg.t("plugins_install_failed"))
            return
        toast(self, self.cfg.t("plugins_installed_toast", plugin.manifest.name),
              "success")
        self.refresh_from_manager()

    def _catalog_install_error(self, error: str) -> None:
        dialogs.error(self, str(error), self.cfg.t("plugins_install_failed"))

    def _catalog_install_finished(self) -> None:
        self._install_worker = None
        self._installing_id = ""
        self.render_catalog()
        self.render_installed()

    def _build_mine(self) -> None:
        lay = QVBoxLayout(self.tab_mine)
        lay.setContentsMargins(10, 10, 6, 8)
        lay.setSpacing(11)

        hint = label(self.cfg.t("plugins_my_hint"), size=12,
                     color=theme.TEXT_DIM, wrap=True)
        lay.addWidget(hint)

        row = QHBoxLayout()
        row.setSpacing(8)
        btn_zip = PrimaryButton(self.cfg.t("plugins_add_zip"))
        btn_zip.set_accent_icon("upload", 15)
        btn_zip.setIconSize(QSize(15, 15))
        btn_zip.clicked.connect(self._add_zip)
        row.addWidget(btn_zip)
        btn_folder = GhostButton(self.cfg.t("plugins_add_folder"), icon_name="folder")
        btn_folder.clicked.connect(self._add_folder)
        row.addWidget(btn_folder)
        btn_open = GhostButton(self.cfg.t("plugins_open_folder"), icon_name="folder")
        btn_open.clicked.connect(lambda: utils.open_path(paths.plugins_dir()))
        row.addWidget(btn_open)
        row.addStretch(1)
        lay.addLayout(row)

        warning = label(self.cfg.t("plugins_my_warning"), size=12,
                        color=theme.WARNING, wrap=True)
        lay.addWidget(warning)
        lay.addStretch(1)

    def _add_zip(self) -> None:
        if self.manager is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, self.cfg.t("plugins_add_zip"), "", "ZIP (*.zip)")
        if not path:
            return
        try:
            data = Path(path).read_bytes()
            manifest = plugin_core.inspect_zip(data)
        except Exception as exc:
            dialogs.error(self, str(exc), self.cfg.t("plugins_install_failed"))
            return
        replace = self._confirm_replace(manifest)
        if replace is None:
            return
        if not self._confirm_third_party(manifest):
            return
        try:
            plugin = self.manager.install_local_zip(data, replace=replace)
        except Exception as exc:
            dialogs.error(self, str(exc), self.cfg.t("plugins_install_failed"))
            return
        toast(self, self.cfg.t("plugins_installed_toast", plugin.manifest.name),
              "success")
        self.tabs.setCurrentIndex(0)
        self.refresh_from_manager()

    def _add_folder(self) -> None:
        if self.manager is None:
            return
        folder = QFileDialog.getExistingDirectory(
            self, self.cfg.t("plugins_add_folder"))
        if not folder:
            return
        try:
            manifest = plugin_core.read_manifest(folder)
        except Exception as exc:
            dialogs.error(self, str(exc), self.cfg.t("plugins_install_failed"))
            return
        replace = self._confirm_replace(manifest)
        if replace is None:
            return
        if not self._confirm_third_party(manifest):
            return
        try:
            plugin = self.manager.install_local_folder(folder, replace=replace)
        except Exception as exc:
            dialogs.error(self, str(exc), self.cfg.t("plugins_install_failed"))
            return
        toast(self, self.cfg.t("plugins_installed_toast", plugin.manifest.name),
              "success")
        self.tabs.setCurrentIndex(0)
        self.refresh_from_manager()

    def _confirm_replace(self, manifest: plugin_core.PluginManifest):
        existing = self.manager.get_installed(manifest.id) if self.manager else None
        if existing is None:
            return False
        if dialogs.confirm(
                self,
                self.cfg.t("plugins_replace_confirm", existing.manifest.name),
                self.cfg.t("plugins_title"),
                yes_text=self.cfg.t("plugins_replace"),
                no_text=self.cfg.t("cancel")):
            return True
        return None

    def _confirm_third_party(self, manifest: plugin_core.PluginManifest) -> bool:
        dlg = dialogs.ThirdPartyPluginDialog(manifest, self)
        return dlg.exec() == QDialog.DialogCode.Accepted

    def _clear_layout(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def refresh(self) -> None:
        self.cfg = get_config()
        self.render_installed()
        if self._catalog_loaded or self._catalog_loading:
            self.render_catalog()
        if (self.tabs.currentIndex() == 1 and not self._catalog_loaded
                and not self._catalog_loading):
            self.load_catalog()

    def refresh_accent(self) -> None:
        self.cfg = get_config()
        self.head_ico.setPixmap(
            icons.make_pixmap("puzzle", theme.accent(self.cfg.get("accent")), 20))
        self.render_installed()
        if self._catalog_loaded or self._catalog_loading:
            self.render_catalog()

    def refresh_from_manager(self) -> None:
        self.cfg = get_config()
        self.render_installed()
        if self._catalog_loaded or self._catalog_loading:
            self.render_catalog()
