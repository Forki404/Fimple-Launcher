from __future__ import annotations

import webbrowser
from typing import Dict, List, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QHBoxLayout, QLabel,
                               QProgressBar, QStackedWidget, QVBoxLayout, QWidget)

from ... import instances as instmod
from ... import modrinth, utils
from ...config import get_config
from ...workers import background, is_alive
from .. import dialogs, icons, theme
from ..widgets import (Badge, Card, Chip, ComboBox, ElidedLabel, FlatCard,
                       GhostButton, IconButton, PrimaryButton, ProgressRow,
                       ScrollArea, SearchBox, TabWidget, label, network_image,
                       toast)

LOADER_FILTERS = [("fabric", "Fabric"), ("forge", "Forge"),
                  ("neoforge", "NeoForge"), ("quilt", "Quilt")]
MODDABLE_LOADERS = ("fabric", "forge", "neoforge", "quilt")

CATEGORIES = ("mod", "shader", "resourcepack")

CATEGORY_CONFIG: Dict[str, dict] = {
    "mod": {
        "title_key": "content_category_mods",
        "icon": "package",
        "search_key": "mods_search",
        "empty_key": "no_mods",
        "hint": "sodium · lithium · iris · iris-and-sodium",
        "installed_key": "mod_installed",
        "uninstalled_key": "mod_uninstalled",
        "uninstall_key": "uninstall_mod",
        "count_key": "mods_count",
    },
    "shader": {
        "title_key": "content_category_shaders",
        "icon": "sun",
        "search_key": "shaders_search",
        "empty_key": "no_shaders",
        "hint": "complementary · bsl · seus · photon",
        "installed_key": "shader_installed",
        "uninstalled_key": "shader_uninstalled",
        "uninstall_key": "uninstall_shader",
        "count_key": "shaders_count",
    },
    "resourcepack": {
        "title_key": "content_category_resourcepacks",
        "icon": "layers",
        "search_key": "resourcepacks_search",
        "empty_key": "no_resourcepacks",
        "hint": "faithful · fresh animations · purebdcraft",
        "installed_key": "resourcepack_installed",
        "uninstalled_key": "resourcepack_uninstalled",
        "uninstall_key": "uninstall_resourcepack",
        "count_key": "resourcepacks_count",
    },
}


def detect_shader_loader(instance: Optional[instmod.Instance]) -> str:
    if instance is None:
        return ""
    if (instance.loader or "").lower() == "optifine":
        return "OptiFine"
    mods_dir = instance.path / "mods"
    if not mods_dir.exists():
        return ""
    meta = modrinth.load_mod_metadata(instance.path)
    try:
        entries = sorted(mods_dir.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        entries = []
    for p in entries:
        try:
            if p.is_dir():
                continue
        except OSError:
            continue
        raw = p.name
        if raw.endswith(".disabled"):
            continue
        lower = raw.lower()
        if not (lower.endswith(".jar") or lower.endswith(".zip")):
            continue
        if "iris" in lower:
            return "Iris"
        if "optifine" in lower:
            return "OptiFine"
        if "oculus" in lower:
            return "Oculus"
        entry = meta.get(raw)
        if not isinstance(entry, dict):
            continue
        hay = f"{entry.get('title', '')} {entry.get('slug', '')}".lower()
        if "iris" in hay:
            return "Iris"
        if "optifine" in hay:
            return "OptiFine"
        if "oculus" in hay:
            return "Oculus"
    return ""


class ContentCategoryView(QWidget):
    def __init__(self, page: "ContentPage", content_type: str,
                 instance: Optional[instmod.Instance]):
        super().__init__()
        self.page = page
        self.w = page.w
        self.cfg = get_config()
        self.content_type = modrinth.content_type_key(content_type)
        self.meta = CATEGORY_CONFIG[self.content_type]
        self.instance: Optional[instmod.Instance] = instance
        self.query = ""
        self.loader_filter = ""
        self.version_filter = instance.base_mc if instance else ""
        self._results: List[modrinth.Project] = []
        self._loading = False
        self._search_started = False
        self._search_generation = 0
        self._search_worker = None
        self._icon_worker = None
        self._install_worker = None
        self._install_generation = 0
        self._install_status = ""
        self._build()
        self.refresh_shader_warning()
        self.render_installed()
        self._reset_browse_placeholder()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        self.progress = ProgressRow()
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        self.shader_warning = FlatCard()
        sw = QHBoxLayout(self.shader_warning)
        sw.setContentsMargins(10, 7, 10, 7)
        sw.setSpacing(8)
        sw_icon = QLabel()
        sw_icon.setPixmap(icons.make_pixmap("alert", theme.WARNING, 16))
        sw_icon.setFixedSize(16, 16)
        sw.addWidget(sw_icon, 0, Qt.AlignTop)
        self.shader_warning_label = label("", size=12, color=theme.TEXT_DIM, wrap=True)
        sw.addWidget(self.shader_warning_label, 1)
        self.shader_warning.setVisible(False)
        root.addWidget(self.shader_warning)

        self.tabs = TabWidget()
        self.tabs.setDocumentMode(True)
        self.tab_browse = QWidget()
        self.tab_installed = QWidget()
        self.tabs.addTab(self.tab_browse, self.cfg.t("content_browse"))
        self.tabs.addTab(self.tab_installed, self.cfg.t("content_installed"))
        self.tabs.currentChanged.connect(self._on_tab)
        root.addWidget(self.tabs, 1)

        self._build_browse()
        self._build_installed()

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(420)
        self._search_timer.timeout.connect(self._do_search)

    def _build_browse(self):
        lay = QVBoxLayout(self.tab_browse)
        lay.setContentsMargins(12, 11, 6, 8)
        lay.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.search = SearchBox(self.cfg.t(self.meta["search_key"]))
        self.search.textChanged.connect(self._on_search_text)
        top.addWidget(self.search, 1)
        lay.addLayout(top)

        self.loader_group = None
        if self.content_type == "mod":
            filters = QHBoxLayout()
            filters.setSpacing(6)
            self.loader_group = QButtonGroup(self)
            self.loader_group.setExclusive(True)
            self.loader_group.buttonClicked.connect(self._on_loader)
            chip = Chip(self.cfg.t("all"))
            chip.setChecked(True)
            chip.setProperty("key", "")
            self.loader_group.addButton(chip)
            filters.addWidget(chip)
            for key, text in LOADER_FILTERS:
                c = Chip(text)
                c.setProperty("key", key)
                self.loader_group.addButton(c)
                filters.addWidget(c)
            filters.addStretch(1)
            lay.addLayout(filters)

        self.loading_bar = QProgressBar()
        self.loading_bar.setRange(0, 0)
        self.loading_bar.setTextVisible(False)
        self.loading_bar.setFixedHeight(4)
        self.loading_bar.setVisible(False)
        lay.addWidget(self.loading_bar)

        self.results_host = QWidget()
        self.results_list = QVBoxLayout(self.results_host)
        self.results_list.setContentsMargins(0, 0, 0, 0)
        self.results_list.setSpacing(8)
        self.results_scroll = ScrollArea()
        self.results_scroll.setWidget(self.results_host)
        self.results_scroll.setVisible(False)
        lay.addWidget(self.results_scroll, 1)

        self.search_status = ElidedLabel("", size=12, color=theme.TEXT_MUTED)
        lay.addWidget(self.search_status)

        self.browse_empty = QWidget()
        el = QVBoxLayout(self.browse_empty)
        el.setAlignment(Qt.AlignCenter)
        el.setSpacing(8)
        self.browse_empty_icon = QLabel()
        self.browse_empty_icon.setAlignment(Qt.AlignCenter)
        el.addWidget(self.browse_empty_icon)
        self.browse_empty_title = label("Modrinth", size=16, bold=True)
        self.browse_empty_title.setAlignment(Qt.AlignCenter)
        el.addWidget(self.browse_empty_title)
        self.browse_empty_hint = label("", size=12, color=theme.TEXT_MUTED, wrap=True)
        self.browse_empty_hint.setAlignment(Qt.AlignCenter)
        self.browse_empty_hint.setMaximumWidth(460)
        hint_row = QHBoxLayout()
        hint_row.addStretch(1)
        hint_row.addWidget(self.browse_empty_hint)
        hint_row.addStretch(1)
        el.addLayout(hint_row)
        lay.addWidget(self.browse_empty, 1)

    def _build_installed(self):
        lay = QVBoxLayout(self.tab_installed)
        lay.setContentsMargins(12, 11, 6, 8)
        lay.setSpacing(10)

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
        ico = QLabel()
        ico.setPixmap(icons.make_pixmap(self.meta["icon"], theme.TEXT_MUTED, 46))
        ico.setAlignment(Qt.AlignCenter)
        el.addWidget(ico)
        self.installed_empty_label = ElidedLabel(
            self.cfg.t(self.meta["empty_key"]), size=12, color=theme.TEXT_MUTED)
        self.installed_empty_label.setAlignment(Qt.AlignCenter)
        el.addWidget(self.installed_empty_label)
        btn = PrimaryButton(self.cfg.t("content_browse"))
        btn.set_accent_icon("search", 15)
        btn.clicked.connect(lambda: self.tabs.setCurrentIndex(0))
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(btn)
        row.addStretch(1)
        el.addLayout(row)
        self.installed_empty.setVisible(False)
        lay.addWidget(self.installed_empty, 1)

    def set_instance(self, inst: Optional[instmod.Instance], force: bool = False):
        old = self.instance
        if (old is None) != (inst is None):
            changed = True
        elif old is not None and inst is not None:
            changed = (old.id != inst.id) or (old.path != inst.path)
        else:
            changed = False
        changed = changed or force
        self.instance = inst
        if changed:
            self.version_filter = inst.base_mc if inst else ""
            self.refresh_shader_warning()
            self.render_installed()
            if self._search_started or self.query:
                self._do_search()
            else:
                self._reset_browse_placeholder()
        else:
            self.refresh_shader_warning()
            self.render_installed()

    def refresh(self):
        self.cfg = get_config()
        self.refresh_shader_warning()
        self.render_installed()

    def on_shown(self):
        self.refresh_shader_warning()
        if self.tabs.currentIndex() == 1:
            self.render_installed()
        if not self._search_started and not self._loading:
            self._do_search()

    def _search_loaders(self) -> List[str]:
        if self.content_type != "mod":
            return []
        if self.loader_filter:
            return [self.loader_filter]
        if self.instance and self.instance.loader in dict(LOADER_FILTERS):
            return [self.instance.loader]
        return [key for key, _ in LOADER_FILTERS]

    def _on_loader(self, btn):
        self.loader_filter = btn.property("key") or ""
        self._on_filters_changed()

    def _on_filters_changed(self):
        self._do_search()

    def _on_search_text(self, text: str):
        self.query = text.strip()
        if self._search_timer:
            self._search_timer.stop()
        self._search_generation += 1
        self._loading = False
        self.loading_bar.setVisible(False)
        if self.query:
            self._search_timer.start()
        else:
            self._do_search()

    def _on_tab(self, idx: int):
        if idx == 0:
            if not self._loading and (
                    not self._search_started or (self.query and not self._results)):
                self._do_search()
        else:
            self.render_installed()

    def _clear_layout(self, lay) -> None:
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w:
                w.setParent(None)
                w.deleteLater()

    def _reset_browse_placeholder(self):
        self._clear_layout(self.results_list)
        self.results_scroll.setVisible(False)
        self.browse_empty.setVisible(True)
        self.browse_empty_icon.setPixmap(
            icons.make_pixmap(self.meta["icon"], theme.TEXT_MUTED, 44))
        self.browse_empty_title.setText("Modrinth")
        self.browse_empty_hint.setText(self.meta["hint"])
        self.search_status.setText("")
        self.search_status.setToolTip("")

    def _show_browse_message(self, glyph: str, title_text: str,
                             hint_text: str, status_text: str = "",
                             tooltip: str = ""):
        self._clear_layout(self.results_list)
        self.results_scroll.setVisible(False)
        self.browse_empty.setVisible(True)
        self.browse_empty_icon.setPixmap(
            icons.make_pixmap(glyph, theme.TEXT_MUTED, 44))
        self.browse_empty_title.setText(title_text)
        self.browse_empty_hint.setText(hint_text)
        self.search_status.setText(status_text)
        self.search_status.setToolTip(tooltip or status_text)

    def _do_search(self):
        if self._search_timer:
            self._search_timer.stop()
        self._search_started = True
        token = self._search_generation = self._search_generation + 1
        query = self.query
        loaders = self._search_loaders()
        gv = self.version_filter or ""
        self._loading = True
        self.loading_bar.setVisible(True)
        self._clear_layout(self.results_list)
        self.results_scroll.setVisible(False)
        self.browse_empty.setVisible(True)
        self.browse_empty_icon.setPixmap(
            icons.make_pixmap("search", theme.TEXT_MUTED, 44))
        self.browse_empty_title.setText(self.cfg.t("mods_searching"))
        self.browse_empty_hint.setText(query or self.meta["hint"])
        self.search_status.setText(self.cfg.t("mods_searching"))
        self.search_status.setToolTip("")

        def work():
            return modrinth.search(query, loaders, gv, self.content_type, 30)

        self._search_worker = background(
            work,
            on_result=lambda res, t=token: self._on_search_result(t, res),
            on_error=lambda e, t=token: self._on_search_error(t, e),
            on_finish=lambda t=token: self._on_search_finished(t),
            parent=self)

    def _on_search_result(self, token: int, projects):
        if token != self._search_generation:
            return
        self._loading = False
        self.loading_bar.setVisible(False)
        self._results = list(projects or [])
        self.render_results()

    def _on_search_error(self, token: int, error: str):
        if token != self._search_generation:
            return
        self._loading = False
        self.loading_bar.setVisible(False)
        self._results = []
        text = str(error or "").strip()
        first = text.splitlines()[0] if text else self.cfg.t("mods_error")
        self._show_browse_message(
            "alert", self.cfg.t("mods_error"), first,
            f"{self.cfg.t('mods_error')}: {first}", text)

    def _on_search_finished(self, token: int):
        if token == self._search_generation:
            self._search_worker = None

    def render_results(self, projects=None):
        if projects is not None:
            self._results = list(projects or [])
        items = list(self._results)
        self._clear_layout(self.results_list)
        if not items:
            hint = f"«{self.query}»" if self.query else self.meta["hint"]
            self._show_browse_message(
                "search", self.cfg.t("empty_search"), hint,
                self.cfg.t("empty_search"))
            return
        self.results_scroll.setVisible(True)
        self.browse_empty.setVisible(False)
        self.search_status.setText(self.cfg.t("search_results", len(items)))
        self.search_status.setToolTip("")
        for p in items:
            row = self._project_row(p)
            self.results_list.addWidget(row)
            self.results_list.setAlignment(row, Qt.AlignTop)
        self.results_list.addStretch(1)

    def _project_row(self, p: modrinth.Project) -> QWidget:
        card = Card()
        card.setMinimumHeight(78)
        lay = QHBoxLayout(card)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(12)
        if p.icon:
            lay.addWidget(network_image(p.icon, 44))
        else:
            box = QLabel()
            box.setPixmap(icons.make_pixmap(self.meta["icon"], theme.TEXT_MUTED, 30))
            box.setFixedSize(44, 44)
            box.setAlignment(Qt.AlignCenter)
            lay.addWidget(box)
        info = QVBoxLayout()
        info.setSpacing(2)
        info.addWidget(ElidedLabel(p.title, size=13, bold=True))
        if p.description:
            d = ElidedLabel(p.description, size=12, color=theme.TEXT_MUTED)
            d.setToolTip(p.description)
            info.addWidget(d)
        lay.addLayout(info, 1)
        lay.addWidget(Badge(f"↓ {p.downloads_text()}", theme.TEXT_MUTED), 0, Qt.AlignVCenter)
        btn = PrimaryButton(self.cfg.t("install"))
        btn.setMinimumWidth(126)
        btn.set_accent_icon("download", 15)
        btn.clicked.connect(lambda _=False, pr=p: self._open_versions(pr))
        lay.addWidget(btn, 0)
        link = IconButton("external", theme.TEXT_MUTED, 32)
        link.setToolTip(self.cfg.t("open_modrinth"))
        link.clicked.connect(lambda _=False, pr=p: webbrowser.open(pr.url))
        lay.addWidget(link, 0)
        return card

    def _open_versions(self, p: modrinth.Project):
        loaders = self._search_loaders() if self.content_type == "mod" else []
        gv = self.instance.base_mc if self.instance else ""
        dlg = dialogs.ModVersionsDialog(
            p, loaders, gv, self, content_type=self.content_type)
        dlg.installed.connect(
            lambda pid, vid, pr=p: self._install_version(pid, vid, pr))
        dlg.exec()

    def _install_version(self, project_id: str, version_id: str,
                         project: Optional[modrinth.Project] = None):
        inst = self.instance
        if not inst:
            dialogs.warn(self, self.cfg.t("instance_none_hint"), self.cfg.t("error"))
            return
        if is_alive(self._install_worker):
            toast(self, self.cfg.t("version_wait"), "warning")
            return
        self.tabs.setCurrentIndex(1)
        title = project.title if project is not None else project_id
        self._install_status = f"{self.cfg.t('installing')} {title}"
        self.progress.setVisible(True)
        self.progress.set(self._install_status, -1)
        self.progress.cancel_btn.setVisible(False)
        token = self._install_generation = self._install_generation + 1
        inst_path = inst.path
        base_mc = inst.base_mc
        ctype = self.content_type
        inst_loaders = [inst.loader] if inst.loader in MODDABLE_LOADERS else []
        missing_text = self.cfg.t("no_compatible_versions", base_mc or "—")

        def work(ctx):
            all_versions = modrinth.versions(project_id)
            target = None
            for v in all_versions:
                if v.id == version_id:
                    target = v
                    break
            if target is None:
                target = modrinth.best_version(
                    project_id, inst_loaders if ctype == "mod" else [], base_mc)
            if target is None:
                raise RuntimeError(missing_text)
            if ctype == "mod":
                loaders = inst_loaders or list(target.loaders)
                return modrinth.install_mod(
                    inst_path, target, progress=ctx.progress, with_deps=True,
                    loaders=loaders, game_version=base_mc, project=project)
            return modrinth.install_content(
                inst_path, ctype, target, progress=ctx.progress,
                with_deps=False, loaders=(), game_version=base_mc,
                project=project)

        self._install_worker = background(
            work,
            on_result=lambda files, t=token, path=inst_path, name=title:
                self._on_install_done(t, path, files, name),
            on_error=lambda e, t=token: self._on_install_error(t, e),
            on_finish=lambda t=token: self._on_install_finished(t),
            on_progress=self._on_install_progress,
            parent=self)

    def _on_install_progress(self, downloaded: int, total: int, percent: int):
        if total and total > 0:
            text = (f"{self._install_status} · "
                    f"{utils.human_size(downloaded)} / {utils.human_size(total)}")
            pct = percent
        else:
            text = f"{self._install_status} · {utils.human_size(downloaded)}"
            pct = -1
        self.progress.set(text, pct)
        self.progress.cancel_btn.setVisible(False)

    def _on_install_done(self, token: int, inst_path, files, title: str):
        if token != self._install_generation:
            return
        name = files[0].name if files else title
        if self.content_type == "mod":
            msg = self.cfg.t("mod_installed", name)
        else:
            msg = self.cfg.t(self.meta["installed_key"], title or name)
        self.progress.set_done(msg)
        self.progress.cancel_btn.setVisible(False)
        QTimer.singleShot(1800, lambda t=token: self._hide_progress(t))
        if self.instance and self.instance.path == inst_path:
            self.render_installed()
            if self.content_type == "shader" and not detect_shader_loader(self.instance):
                toast(self, self.cfg.t("shader_loader_missing_installed", title or name),
                      "warning", 5500)
            else:
                toast(self, msg, "success")
        else:
            toast(self, msg, "success")
        self.page.update_subtitle()
        if hasattr(self.w, "refresh_all"):
            self.w.refresh_all()

    def _hide_progress(self, token: int):
        if token == self._install_generation:
            self.progress.setVisible(False)

    def _on_install_error(self, token: int, error: str):
        if token != self._install_generation:
            return
        self.progress.setVisible(False)
        dialogs.error(self, str(error), self.cfg.t("error"))

    def _on_install_finished(self, token: int):
        if token == self._install_generation:
            self._install_worker = None

    def refresh_shader_warning(self):
        if self.content_type != "shader":
            return
        inst = self.instance
        if inst is not None and not detect_shader_loader(inst):
            self.shader_warning_label.setText(
                self.cfg.t("shader_loader_missing", inst.id))
            self.shader_warning.setVisible(True)
        else:
            self.shader_warning.setVisible(False)

    def render_installed(self):
        self._clear_layout(self.installed_list)
        if not self.instance:
            self.installed_scroll.setVisible(False)
            self.installed_empty.setVisible(True)
            self.installed_empty_label.setText(self.cfg.t("instance_none_hint"))
            self.installed_empty_label.setToolTip("")
            return
        self.installed_empty_label.setText(self.cfg.t(self.meta["empty_key"]))
        items = modrinth.list_installed_content(self.instance.path, self.content_type)
        meta = modrinth.load_content_metadata(self.instance.path, self.content_type)
        self.installed_scroll.setVisible(bool(items))
        self.installed_empty.setVisible(not items)
        if not items:
            return
        missing = []
        for item in items:
            entry = meta.get(item.name)
            if modrinth.mod_needs_resolution(entry):
                missing.append(item.name)
            row = self._installed_row(item, entry)
            self.installed_list.addWidget(row)
            self.installed_list.setAlignment(row, Qt.AlignTop)
        self.installed_list.addStretch(1)
        if missing:
            self._resolve_installed_meta()

    def _resolve_installed_meta(self):
        if not self.instance or is_alive(self._icon_worker):
            return
        inst_path = self.instance.path
        ctype = self.content_type

        def work():
            if ctype == "mod":
                return modrinth.resolve_installed_mods(inst_path)
            return modrinth.resolve_installed_content(inst_path, ctype)

        self._icon_worker = background(
            work,
            on_result=lambda _meta: self._on_meta_resolved(inst_path),
            on_error=lambda e: utils.log(f"Modrinth метаданные ({ctype}): {e}", "WARN"),
            on_finish=self._on_meta_finished,
            parent=self)

    def _on_meta_resolved(self, inst_path):
        if self.instance and self.instance.path == inst_path:
            self.render_installed()

    def _on_meta_finished(self):
        self._icon_worker = None

    def _installed_row(self, item: modrinth.InstalledItem,
                       entry: Optional[dict]) -> QWidget:
        card = FlatCard()
        lay = QHBoxLayout(card)
        lay.setContentsMargins(10, 6, 8, 6)
        lay.setSpacing(10)
        lay.setAlignment(Qt.AlignVCenter)
        accent = theme.accent(self.cfg.get("accent"))
        icon_color = accent if item.enabled else theme.TEXT_MUTED
        icon_url = modrinth.mod_icon_for(entry)
        if icon_url:
            fallback = icons.make_pixmap(self.meta["icon"], icon_color, 16)
            ico = network_image(icon_url, 22, fallback=fallback)
            lay.addWidget(ico, 0, Qt.AlignVCenter)
        else:
            ico = QLabel()
            ico.setPixmap(icons.make_pixmap(self.meta["icon"], icon_color, 16))
            lay.addWidget(ico, 0, Qt.AlignVCenter)
        nm = ElidedLabel(item.name, size=12, bold=not item.enabled,
                         color=theme.TEXT if item.enabled else theme.TEXT_MUTED)
        tips = []
        title_meta = str((entry or {}).get("title") or "").strip()
        if title_meta:
            tips.append(title_meta)
        tips.append(str(item.path))
        nm.setToolTip("\n".join(tips))
        lay.addWidget(nm, 1)
        version = str((entry or {}).get("version") or "").strip()
        if version:
            vtext = version if version.lower().startswith("v") else f"v{version}"
            lay.addWidget(Badge(vtext, theme.INFO), 0, Qt.AlignVCenter)
        if self.content_type == "mod":
            state = Badge("✓" if item.enabled else "✕",
                          accent if item.enabled else theme.TEXT_MUTED)
            state.setFixedWidth(30)
            lay.addWidget(state, 0, Qt.AlignVCenter)
        if not item.is_dir:
            try:
                size_bytes = item.path.stat().st_size
            except OSError:
                size_bytes = 0
            lay.addWidget(label(utils.human_size(size_bytes), size=11,
                                color=theme.TEXT_MUTED))
        if self.content_type == "mod":
            toggle = GhostButton(self.cfg.t("disable") if item.enabled
                                 else self.cfg.t("enable"))
            toggle.setFixedWidth(66)
            toggle.clicked.connect(lambda _=False, it=item: self._toggle(it))
            lay.addWidget(toggle)
        rm = IconButton("trash", theme.DANGER, 30,
                        tip=self.cfg.t(self.meta["uninstall_key"]))
        rm.clicked.connect(lambda _=False, it=item: self._remove_item(it))
        lay.addWidget(rm)
        return card

    def _toggle(self, item: modrinth.InstalledItem):
        if self.content_type != "mod":
            return
        try:
            modrinth.set_mod_enabled(item.path, not item.enabled)
        except OSError as e:
            utils.log(f"Не удалось переключить мод {item.path}: {e}", "WARN")
            dialogs.error(self, str(e), self.cfg.t("error"))
            return
        self.render_installed()
        self.page.update_subtitle()
        if hasattr(self.w, "refresh_all"):
            self.w.refresh_all()

    def _remove_item(self, item: modrinth.InstalledItem):
        if not self.instance:
            return
        name = item.name
        if not dialogs.confirm(
                self, self.cfg.t("uninstall_confirm", name),
                self.cfg.t(self.meta["uninstall_key"]),
                yes_text=self.cfg.t("uninstall_mod"),
                no_text=self.cfg.t("cancel")):
            return
        if not modrinth.remove_content(self.instance.path, self.content_type, item.path):
            dialogs.error(self, self.cfg.t("delete_failed", name),
                          self.cfg.t("error"))
            return
        toast(self, self.cfg.t(self.meta["uninstalled_key"], name), "success")
        self.render_installed()
        self.page.update_subtitle()
        if hasattr(self.w, "refresh_all"):
            self.w.refresh_all()


class ContentPage(QWidget):
    def __init__(self, window, instance: Optional[instmod.Instance] = None):
        super().__init__()
        self.w = window
        self.cfg = get_config()
        self.instance: Optional[instmod.Instance] = instance or window.selected_instance()
        self.current_category = "mod"
        self.views: Dict[str, ContentCategoryView] = {}
        self._build()
        self._reload_combo()
        self._update_folder_button()
        self.update_subtitle()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(14)

        head = QHBoxLayout()
        box = QVBoxLayout()
        box.setSpacing(3)
        box.addWidget(label(self.cfg.t("nav_mods"), size=25, bold=True))
        self.subtitle = ElidedLabel("", size=13, color=theme.TEXT_DIM)
        box.addWidget(self.subtitle)
        head.addLayout(box, 1)

        head.addWidget(label(self.cfg.t("version"), obj="Dim"))
        self.instance_combo = ComboBox()
        self.instance_combo.setMinimumWidth(220)
        self.instance_combo.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.instance_combo.setMinimumContentsLength(18)
        self.instance_combo.currentIndexChanged.connect(self._on_instance_changed)
        head.addWidget(self.instance_combo)
        self.btn_folder = GhostButton(self.cfg.t("open_folder"), icon_name="folder")
        self.btn_folder.clicked.connect(self._open_current_dir)
        head.addWidget(self.btn_folder)
        root.addLayout(head)

        cats = QHBoxLayout()
        cats.setSpacing(7)
        self.category_group = QButtonGroup(self)
        self.category_group.setExclusive(True)
        self.category_group.buttonClicked.connect(self._on_category_clicked)
        accent = theme.accent(self.cfg.get("accent"))
        colors = {"mod": accent, "shader": theme.WARNING,
                  "resourcepack": theme.INFO}
        self.category_chips: Dict[str, Chip] = {}
        for key in CATEGORIES:
            meta = CATEGORY_CONFIG[key]
            chip = Chip(self.cfg.t(meta["title_key"]))
            chip.setProperty("key", key)
            chip.setIcon(icons.make_icon(meta["icon"], colors[key], 15))
            chip.setChecked(key == self.current_category)
            self.category_group.addButton(chip)
            self.category_chips[key] = chip
            cats.addWidget(chip)
        cats.addStretch(1)
        root.addLayout(cats)

        self.stack = QStackedWidget()
        for key in CATEGORIES:
            view = ContentCategoryView(self, key, self.instance)
            self.views[key] = view
            self.stack.addWidget(view)
        self.category_views = self.views
        root.addWidget(self.stack, 1)

    def _reload_combo(self):
        self.instance_combo.blockSignals(True)
        self.instance_combo.clear()
        selected_idx = -1
        for inst in instmod.repo().all():
            self.instance_combo.addItem(f"{inst.label} · {inst.base_mc}", inst.id)
            if self.instance and inst.id == self.instance.id:
                selected_idx = self.instance_combo.count() - 1
        if not self.instance_combo.count():
            self.instance = None
        elif selected_idx >= 0:
            self.instance_combo.setCurrentIndex(selected_idx)
        else:
            self.instance_combo.setCurrentIndex(-1)
        self.instance_combo.blockSignals(False)

    def _on_category_clicked(self, btn):
        key = btn.property("key") or ""
        self._set_category(key)

    def _set_category(self, key: str):
        if key not in self.views:
            return
        self.current_category = key
        self.stack.setCurrentWidget(self.views[key])
        chip = self.category_chips.get(key)
        if chip is not None:
            chip.setChecked(True)
        self._update_folder_button()
        self.views[key].on_shown()
        self.update_subtitle()

    def _update_folder_button(self):
        meta = CATEGORY_CONFIG[self.current_category]
        self.btn_folder.setToolTip(
            f"{self.cfg.t('open_folder')}: {self.cfg.t(meta['title_key'])}")

    def set_instance(self, inst: Optional[instmod.Instance]):
        self.instance = inst
        self._reload_combo()
        for view in self.views.values():
            view.set_instance(inst)
        self.update_subtitle()

    def refresh(self):
        self.cfg = get_config()
        self.subtitle.setFont(theme.ui_font(13))
        self._reload_combo()
        for view in self.views.values():
            view.refresh()
        self.update_subtitle()

    def on_shown(self):
        self.views[self.current_category].on_shown()

    def _on_instance_changed(self, idx: int):
        if idx < 0:
            return
        iid = self.instance_combo.itemData(idx)
        inst = instmod.repo().get(iid)
        if not inst:
            return
        self.instance = inst
        if hasattr(self.w, "select_instance"):
            self.w.select_instance(iid)
        self._reload_combo()
        for view in self.views.values():
            view.set_instance(inst)
        self.update_subtitle()
        self.views[self.current_category].on_shown()

    def update_subtitle(self):
        inst = self.instance
        if not inst:
            self.subtitle.setText(self.cfg.t("instance_none_hint"))
            return
        meta = CATEGORY_CONFIG[self.current_category]
        try:
            count = len(modrinth.list_installed_content(
                inst.path, self.current_category))
        except Exception:
            count = 0
        unit = self.cfg.t(meta["count_key"])
        self.subtitle.setText(
            f"{self.cfg.t('content_of_instance', inst.id)} · {inst.base_mc} · "
            f"{count} {unit}")

    def render_installed(self):
        for view in self.views.values():
            view.render_installed()
        self.update_subtitle()

    def _open_current_dir(self):
        if not self.instance:
            return
        folder = self.instance.path / modrinth.CONTENT_DIRS[self.current_category]
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        utils.open_path(folder)
