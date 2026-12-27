from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QSizePolicy,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import fimple, instances as instmod, mrpack, utils
from ..config import get_config
from . import dialogs, icons, theme
from .fimple_dialogs import _AsyncDialog
from .widgets import (Badge, FlatCard, GhostButton, PrimaryButton,
                      ProgressRow, RoundCheckBox, ScrollArea, label)


def _loader_label(loader: str) -> str:
    return instmod.LOADER_LABELS.get(loader, (loader or "").capitalize())


def _format_loader(loader: str, version: str) -> str:
    name = _loader_label(loader)
    version = (version or "").strip()
    if loader == "vanilla":
        return name
    if version:
        return f"{name} {version}"
    return f"{name} ({get_config().t('fimple_loader_unknown_version')})"


def _stage_text(key: str) -> str:
    cfg = get_config()
    key = (key or "").strip()
    if not key:
        return cfg.t("fimple_working")
    name = f"mrp_stage_{key}"
    text = cfg.t(name)
    if text == name:
        return cfg.t("fimple_working")
    return text


def _clean_error(message: str) -> str:
    text = str(message or "").strip()
    if "\n" in text:
        first = text.splitlines()[0].strip()
        if first:
            return first
    return text


class MrpackPreviewDialog(_AsyncDialog):
    def __init__(self, package_path, parent=None):
        super().__init__(parent)
        cfg = get_config()
        self.package_path = Path(package_path)
        self.info: Optional[mrpack.MrpackInfo] = None
        self.instance_id = ""
        self.selected_optional: List[str] = []
        self.error_message = ""
        self.cancelled = False
        self._optional_checks: Dict[str, RoundCheckBox] = {}
        self._optional_count_label = None
        self._optional_all_btn = None
        self._optional_none_btn = None

        self.setWindowTitle(cfg.t("mrp_import_title"))
        self.setMinimumWidth(560)
        self.resize(560, 250)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(12)

        accent = theme.accent(cfg.get("accent", "blue"))
        head = QHBoxLayout()
        head.setSpacing(12)
        ico = QLabel()
        ico.setPixmap(icons.make_pixmap("download", accent, 28))
        head.addWidget(ico, 0, Qt.AlignTop)
        box = QVBoxLayout()
        box.setSpacing(2)
        box.addWidget(label(cfg.t("mrp_import_title"), size=18, bold=True))
        box.addWidget(label(self.package_path.name, obj="Hint"))
        head.addLayout(box, 1)
        root.addLayout(head)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        self.loading_page = QWidget()
        lp = QVBoxLayout(self.loading_page)
        lp.setContentsMargins(0, 0, 0, 0)
        lp.setSpacing(10)
        lp.addStretch(1)
        self.progress_row = ProgressRow(self.loading_page)
        self._wire_progress_row(self.progress_row)
        self.progress_row.set(cfg.t("mrp_preview_loading"), -1)
        lp.addWidget(self.progress_row)
        lp.addStretch(2)
        self.stack.addWidget(self.loading_page)
        self.stack.setCurrentWidget(self.loading_page)

        self._start_inspect()

    def _start_inspect(self) -> None:
        package = self.package_path

        def work(ctx):
            try:
                return mrpack.inspect_mrpack(
                    package, cancelled=lambda: ctx.is_cancelled)
            except mrpack.OperationCancelled:
                return None

        self._run_async(work)

    def _on_cancelling(self) -> None:
        self.progress_row.set(get_config().t("fimple_cancelling"), -1)
        self.progress_row.cancel_btn.setEnabled(False)

    def _finish_ok(self, result) -> None:
        if result is None:
            self._finish_cancelled()
            return
        self.info = result
        page = self._build_content(result)
        self.stack.addWidget(page)
        self.stack.setCurrentWidget(page)
        self.resize(700, 600)

    def _finish_cancelled(self) -> None:
        self.cancelled = True
        self._force_reject()

    def _finish_error(self, message: str) -> None:
        text = _clean_error(message)
        self.error_message = text
        dialogs.error(self, text, get_config().t("mrp_import_title"))
        self._force_reject()

    def _build_content(self, info: mrpack.MrpackInfo) -> ScrollArea:
        cfg = get_config()
        accent = theme.accent(cfg.get("accent", "blue"))
        scroll = ScrollArea()
        content = QWidget()
        content.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(10)

        lay.addWidget(label(info.name, size=20, bold=True, wrap=True))
        summary_text = (info.summary or "").strip()
        if not summary_text:
            summary_text = cfg.t("mrp_preview_summary_empty")
        summary = label(summary_text, size=12, color=theme.TEXT_DIM, wrap=True)
        summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(summary)

        meta_card = FlatCard()
        ml = QVBoxLayout(meta_card)
        ml.setContentsMargins(14, 11, 14, 11)
        ml.setSpacing(6)
        badges = QHBoxLayout()
        badges.setSpacing(7)
        badges.addWidget(Badge(f"MC {info.minecraft_version}", accent))
        badges.addWidget(Badge(_format_loader(info.loader, info.loader_version),
                               theme.INFO))
        badges.addWidget(Badge(
            cfg.t("fimple_preview_size", utils.human_size(info.archive_size)),
            theme.TEXT_MUTED))
        badges.addStretch(1)
        ml.addLayout(badges)
        ml.addWidget(label(
            cfg.t("mrp_preview_version_id", info.version_id),
            size=11, color=theme.TEXT_MUTED, wrap=True))
        ml.addWidget(label(
            cfg.t("mrp_preview_files_counts", info.total_files,
                  info.required_count, info.optional_count),
            size=12, color=theme.TEXT_DIM, wrap=True))
        if info.unsupported_count:
            ml.addWidget(label(
                cfg.t("mrp_preview_skipped", info.unsupported_count),
                size=12, color=theme.WARNING, wrap=True))
        if info.overrides_count:
            ml.addWidget(label(
                cfg.t("mrp_preview_overrides", info.overrides_count,
                      utils.human_size(info.overrides_size)),
                size=12, color=theme.TEXT_DIM, wrap=True))
        lay.addWidget(meta_card)

        if info.optional_files:
            opt_card = FlatCard()
            ol = QVBoxLayout(opt_card)
            ol.setContentsMargins(14, 11, 14, 12)
            ol.setSpacing(6)
            head = QHBoxLayout()
            head.setSpacing(6)
            head.addWidget(label(cfg.t("mrp_optional_title"), size=13,
                                 bold=True))
            head.addStretch(1)
            self._optional_all_btn = GhostButton(
                cfg.t("mrp_optional_select_all"))
            self._optional_all_btn.clicked.connect(
                lambda: self._set_all_optional(True))
            self._optional_none_btn = GhostButton(
                cfg.t("mrp_optional_select_none"))
            self._optional_none_btn.clicked.connect(
                lambda: self._set_all_optional(False))
            head.addWidget(self._optional_all_btn)
            head.addWidget(self._optional_none_btn)
            ol.addLayout(head)
            ol.addWidget(label(cfg.t("mrp_optional_hint"), size=11,
                               color=theme.TEXT_MUTED, wrap=True))
            self._optional_count_label = label("", size=11,
                                               color=theme.TEXT_DIM)
            ol.addWidget(self._optional_count_label)

            self.optional_scroll = ScrollArea()
            self.optional_scroll.setMinimumHeight(54)
            self.optional_scroll.setMaximumHeight(180)
            self.optional_scroll.body.setSpacing(6)
            for f in info.optional_files:
                cb = RoundCheckBox(f.path)
                tip = f.path
                if f.file_size is not None:
                    tip += f" · {utils.human_size(f.file_size)}"
                cb.setToolTip(tip)
                cb.setChecked(True)
                cb.toggled.connect(self._update_optional_count)
                self._optional_checks[f.path] = cb
                self.optional_scroll.body.addWidget(cb)
            self.optional_scroll.body.addStretch(1)
            ol.addWidget(self.optional_scroll)
            lay.addWidget(opt_card)

        inst_card = FlatCard()
        il = QVBoxLayout(inst_card)
        il.setContentsMargins(14, 11, 14, 12)
        il.setSpacing(6)
        il.addWidget(label(cfg.t("fimple_instance_name"), size=12,
                           color=theme.TEXT_DIM, bold=True))
        self.name_edit = QLineEdit(info.name)
        self.name_edit.setPlaceholderText(cfg.t("fimple_name_placeholder"))
        self.name_edit.textChanged.connect(self._validate_name)
        self.name_edit.returnPressed.connect(self._accept_import)
        il.addWidget(self.name_edit)
        id_row = QHBoxLayout()
        id_row.setSpacing(8)
        self.id_label = label("", size=11, color=theme.TEXT_MUTED, wrap=True)
        id_row.addWidget(self.id_label, 1)
        self.suggest_btn = GhostButton(cfg.t("fimple_instance_suggest"),
                                       icon_name="refresh")
        self.suggest_btn.clicked.connect(self._suggest_name)
        id_row.addWidget(self.suggest_btn, 0)
        il.addLayout(id_row)
        self.name_status = label("", size=11, wrap=True)
        self.name_status.setVisible(False)
        il.addWidget(self.name_status)
        lay.addWidget(inst_card)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        cancel = GhostButton(cfg.t("cancel"))
        cancel.clicked.connect(self.reject)
        self.import_btn = PrimaryButton(cfg.t("fimple_import_button"))
        self.import_btn.set_accent_icon("download", 15)
        self.import_btn.clicked.connect(self._accept_import)
        buttons.addWidget(cancel)
        buttons.addWidget(self.import_btn)
        lay.addLayout(buttons)

        scroll.body.addWidget(content, 0, Qt.AlignTop)
        if self._optional_count_label is not None:
            self._update_optional_count()
        self._validate_name()
        return scroll

    def _set_all_optional(self, checked: bool) -> None:
        for cb in self._optional_checks.values():
            cb.blockSignals(True)
            cb.setChecked(checked)
            cb.blockSignals(False)
        self._update_optional_count()

    def _update_optional_count(self, *_args) -> None:
        if self._optional_count_label is None:
            return
        total = len(self._optional_checks)
        selected = sum(1 for cb in self._optional_checks.values()
                       if cb.isChecked())
        self._optional_count_label.setText(
            get_config().t("mrp_optional_selected", selected, total))
        if self._optional_all_btn is not None:
            self._optional_all_btn.setEnabled(selected < total)
        if self._optional_none_btn is not None:
            self._optional_none_btn.setEnabled(selected > 0)

    def _collect_selected_optional(self) -> List[str]:
        return [path for path, cb in self._optional_checks.items()
                if cb.isChecked()]

    def _set_name_status(self, text: str, color: str = "") -> None:
        if not text:
            self.name_status.setVisible(False)
            self.name_status.setText("")
            return
        from PySide6.QtGui import QColor

        c = QColor(color or theme.TEXT_DIM).name()
        self.name_status.setStyleSheet(f"color:{c};background:transparent;")
        self.name_status.setText(text)
        self.name_status.setVisible(True)

    def _validate_name(self, *_args) -> None:
        if not hasattr(self, "import_btn"):
            return
        cfg = get_config()
        text = self.name_edit.text().strip()
        candidate = fimple.make_instance_id(text) if text else ""
        if not text:
            self.id_label.setText(cfg.t("fimple_instance_id", "—"))
            self._set_name_status(cfg.t("fimple_name_required"), theme.WARNING)
            self.import_btn.setEnabled(False)
            self.suggest_btn.setEnabled(True)
            return
        if not candidate:
            self.id_label.setText(cfg.t("fimple_instance_id", "—"))
            self._set_name_status(cfg.t("fimple_instance_id_invalid"),
                                  theme.DANGER)
            self.import_btn.setEnabled(False)
            self.suggest_btn.setEnabled(True)
            return
        self.id_label.setText(cfg.t("fimple_instance_id", candidate))
        if fimple.instance_id_available(candidate):
            self._set_name_status("")
            self.import_btn.setEnabled(True)
            self.suggest_btn.setEnabled(False)
        else:
            self._set_name_status(cfg.t("fimple_instance_exists", candidate),
                                  theme.DANGER)
            self.import_btn.setEnabled(False)
            self.suggest_btn.setEnabled(True)

    def _suggest_name(self) -> None:
        if not hasattr(self, "name_edit"):
            return
        base = self.name_edit.text().strip()
        if not base and self.info is not None:
            base = self.info.name
        suggestion = fimple.suggest_instance_id(base or "modpack")
        self.name_edit.setText(suggestion)
        self.name_edit.setFocus()

    def _accept_import(self) -> None:
        if not hasattr(self, "import_btn") or not self.import_btn.isEnabled():
            return
        self._validate_name()
        if not self.import_btn.isEnabled():
            return
        candidate = fimple.make_instance_id(self.name_edit.text().strip())
        if not candidate:
            return
        self.instance_id = candidate
        self.selected_optional = self._collect_selected_optional()
        self.accept()


class MrpackProgressDialog(_AsyncDialog):
    def __init__(self, parent=None, *, package_path=None, instance_id: str = "",
                 include_optional: Optional[List[str]] = None,
                 subtitle: str = ""):
        super().__init__(parent)
        cfg = get_config()
        self.package_path = str(package_path) if package_path is not None else ""
        self.instance_id = instance_id
        self.include_optional = (None if include_optional is None
                                 else [str(p) for p in include_optional])
        self.result_data: Optional[mrpack.MrpackResult] = None
        self.error_message = ""
        self.cancelled = False
        self._stage_key = "analyze"
        self._percent = 0

        subtitle_text = subtitle or Path(self.package_path).name
        self.setWindowTitle(cfg.t("mrp_import_title"))
        self.setMinimumWidth(580)
        self.resize(660, 290)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(12)

        accent = theme.accent(cfg.get("accent", "blue"))
        head = QHBoxLayout()
        head.setSpacing(12)
        ico = QLabel()
        ico.setPixmap(icons.make_pixmap("download", accent, 28))
        head.addWidget(ico, 0, Qt.AlignTop)
        box = QVBoxLayout()
        box.setSpacing(2)
        box.addWidget(label(cfg.t("mrp_import_title"), size=18, bold=True))
        self.subtitle_label = label(subtitle_text, obj="Hint", wrap=True)
        box.addWidget(self.subtitle_label)
        head.addLayout(box, 1)
        root.addLayout(head)

        self.progress = ProgressRow(self)
        self._wire_progress_row(self.progress)
        self.progress.set(_stage_text(self._stage_key), 0)
        root.addWidget(self.progress)

        self.detail_label = label("", size=11, color=theme.TEXT_MUTED,
                                  wrap=True)
        self.detail_label.setVisible(False)
        root.addWidget(self.detail_label)
        self.files_label = label("", size=11, color=theme.TEXT_DIM)
        self.files_label.setVisible(False)
        root.addWidget(self.files_label)

        self.error_card = FlatCard()
        el = QVBoxLayout(self.error_card)
        el.setContentsMargins(14, 12, 14, 12)
        el.setSpacing(6)
        el.addWidget(label(cfg.t("mrp_stage_error"), size=13, bold=True,
                           color=theme.DANGER, wrap=True))
        self.error_label = label("", size=12, color=theme.TEXT_DIM, wrap=True)
        self.error_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        el.addWidget(self.error_label)
        self.error_card.setVisible(False)
        root.addWidget(self.error_card)

        root.addStretch(1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        self.cancel_btn = GhostButton(cfg.t("cancel"))
        self.cancel_btn.clicked.connect(self.cancel_current)
        self.close_btn = GhostButton(cfg.t("close"))
        self.close_btn.clicked.connect(self.reject)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.close_btn)
        root.addLayout(buttons)
        self.close_btn.setVisible(False)

        self._start_import()

    def _start_import(self) -> None:
        self.cancelled = False
        self.error_message = ""
        self._stage_key = "analyze"
        self._percent = 0
        self.progress.set(_stage_text(self._stage_key), 0)
        self.detail_label.setText("")
        self.detail_label.setVisible(False)
        self.files_label.setText("")
        self.files_label.setVisible(False)
        self.error_card.setVisible(False)
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setVisible(True)
        self.close_btn.setVisible(False)
        self.resize(660, 290)
        package = self.package_path
        instance_id = self.instance_id
        include_optional = self.include_optional

        def work(ctx):
            try:
                return mrpack.import_mrpack(
                    package,
                    instance_id=instance_id,
                    include_optional=include_optional,
                    progress=lambda done, total, percent: ctx.progress(
                        done, total, percent),
                    status=lambda key: ctx.status(str(key)),
                    detail=lambda text: ctx.detail(str(text)),
                    cancelled=lambda: ctx.is_cancelled,
                )
            except mrpack.OperationCancelled:
                return None

        self._run_async(work, on_progress=self._on_progress,
                        on_status=self._on_status,
                        on_detail=self._on_detail)

    def _on_progress(self, downloaded, total, percent) -> None:
        if self._cancel_requested:
            return
        self._percent = max(0, min(100, int(percent)))
        self.progress.set(_stage_text(self._stage_key), self._percent)
        total = int(total or 0)
        if total > 0:
            self.files_label.setText(get_config().t(
                "mrp_files_progress", int(downloaded or 0), total))
            self.files_label.setVisible(True)
        else:
            self.files_label.setVisible(False)

    def _on_status(self, key: str) -> None:
        self._stage_key = str(key or "")
        if self._cancel_requested:
            return
        self.progress.set(_stage_text(self._stage_key), self._percent)

    def _on_detail(self, text: str) -> None:
        if self._cancel_requested:
            return
        value = str(text or "")
        self.detail_label.setText(value)
        self.detail_label.setVisible(bool(value))

    def _on_cancelling(self) -> None:
        self.progress.set(get_config().t("fimple_cancelling"), -1)
        self.progress.cancel_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        self.close_btn.setEnabled(False)

    def _finish_ok(self, result) -> None:
        if result is None:
            self._finish_cancelled()
            return
        self.result_data = result
        self.accept()

    def _finish_cancelled(self) -> None:
        self.cancelled = True
        self._force_reject()

    def _finish_error(self, message: str) -> None:
        cfg = get_config()
        text = _clean_error(message)
        self.error_message = text
        self._stage_key = "error"
        self.progress.set(cfg.t("mrp_stage_error"), self._percent)
        self.progress.cancel_btn.setVisible(False)
        self.progress.cancel_btn.setEnabled(False)
        self.detail_label.setVisible(False)
        self.files_label.setVisible(False)
        self.error_label.setText(text)
        self.error_card.setVisible(True)
        self.cancel_btn.setVisible(False)
        self.close_btn.setVisible(True)
        self.close_btn.setEnabled(True)
        self.resize(680, 380)
