from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QSizePolicy, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import fimple, instances as instmod, paths, utils
from ..config import get_config
from ..workers import background
from . import dialogs, icons, theme
from .widgets import (Badge, ElidedLabel, FlatCard, GhostButton, PrimaryButton,
                      ProgressRow, RoundCheckBox, ScrollArea, label)


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()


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


def _stage_text(key: str, mode: str = "import") -> str:
    cfg = get_config()
    key = (key or "").strip()
    if mode == "export" and key in ("prepare", "files"):
        return cfg.t(f"fimple_stage_export_{key}")
    if not key:
        return cfg.t("fimple_working")
    name = f"fimple_stage_{key}"
    text = cfg.t(name)
    if text == name:
        return cfg.t("fimple_working")
    return text


def _safe_export_filename(name: str) -> str:
    raw = (name or "").strip()
    bad = '<>:"/\\|?*'
    cleaned = "".join(
        "_" if (ch in bad or ord(ch) < 32) else ch for ch in raw
    ).strip(" .")
    if not cleaned:
        cleaned = "modpack"
    cleaned = cleaned[:120].rstrip(" .") or "modpack"
    if not cleaned.lower().endswith(fimple.EXTENSION):
        cleaned += fimple.EXTENSION
    return cleaned


def _names_summary(names: List[str], limit: int = 12) -> str:
    if not names:
        return ""
    shown = ", ".join(names[:limit])
    if len(names) > limit:
        shown += f" … +{len(names) - limit}"
    return shown


class _AsyncDialog(QDialog):
    """Base dialog running background workers without blocking the UI thread."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setModal(True)
        self.setStyleSheet(theme.stylesheet(get_config().get("accent", "blue")))
        self._worker = None
        self._busy = False
        self._cancel_requested = False
        self._close_after_cancel = False
        self._has_result = False
        self._result = None
        self._error_text = ""

    def _run_async(self, fn, *, on_progress=None, on_status=None,
                   on_detail=None) -> None:
        self._busy = True
        self._cancel_requested = False
        self._close_after_cancel = False
        self._has_result = False
        self._result = None
        self._error_text = ""
        self._worker = background(
            fn,
            on_result=self._capture_result,
            on_error=self._capture_error,
            on_finish=self._worker_finished,
            parent=None,
            on_progress=on_progress,
            on_status=on_status,
            on_detail=on_detail,
        )

    def _capture_result(self, value) -> None:
        self._has_result = True
        self._result = value

    def _capture_error(self, message) -> None:
        text = str(message or "")
        if self._cancel_requested:
            first = text.strip().splitlines()[0].strip().lower() if text.strip() else ""
            if "отмен" in first or "cancel" in first:
                return
        self._error_text = text

    def _worker_finished(self) -> None:
        if not self._busy:
            return
        self._busy = False
        self._worker = None
        has_result = self._has_result
        result = self._result
        error = self._error_text
        cancelled = self._cancel_requested
        self._has_result = False
        self._result = None
        self._error_text = ""
        if error:
            self._finish_error(error)
        elif has_result and result is not None:
            self._finish_ok(result)
        elif cancelled or (has_result and result is None):
            self._finish_cancelled()
        elif has_result:
            self._finish_ok(result)
        else:
            self._finish_error(get_config().t("fimple_error_generic"))

    def cancel_current(self) -> None:
        if not self._busy or self._cancel_requested:
            return
        self._cancel_requested = True
        worker = self._worker
        if worker is not None:
            try:
                worker.requestInterruption()
            except RuntimeError:
                pass
        self._on_cancelling()

    def _wire_progress_row(self, row: ProgressRow) -> None:
        try:
            row.cancel_btn.clicked.disconnect()
        except (RuntimeError, TypeError):
            pass
        row.cancel_btn.clicked.connect(self.cancel_current)

    def reject(self) -> None:
        if self._busy:
            self._close_after_cancel = True
            self.cancel_current()
            return
        super().reject()

    def closeEvent(self, event) -> None:
        if self._busy:
            event.ignore()
            self._close_after_cancel = True
            self.cancel_current()
            return
        super().closeEvent(event)

    def _force_reject(self) -> None:
        self._busy = False
        self._worker = None
        QDialog.reject(self)

    def _on_cancelling(self) -> None:
        pass

    def _finish_ok(self, result) -> None:
        self.accept()

    def _finish_error(self, message: str) -> None:
        dialogs.error(self, message, self.windowTitle())
        self._force_reject()

    def _finish_cancelled(self) -> None:
        self._force_reject()


class ExportDialog(_AsyncDialog):
    def __init__(self, instance: instmod.Instance, parent=None):
        super().__init__(parent)
        cfg = get_config()
        self.instance = instance
        self.analysis: Optional[fimple.ExportAnalysis] = None
        self.plan: Optional[fimple.ExportPlan] = None
        self.exported_path: Optional[Path] = None
        self._phase = "analyzing"
        self._stage_key = "hash_mods"
        self._percent = 0

        self.setWindowTitle(cfg.t("fimple_export_title"))
        self.setMinimumWidth(600)
        self.resize(660, 680)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(14)

        accent = theme.accent(cfg.get("accent", "blue"))
        head = QHBoxLayout()
        head.setSpacing(12)
        ico = QLabel()
        ico.setPixmap(icons.make_pixmap("upload", accent, 28))
        head.addWidget(ico, 0, Qt.AlignTop)
        box = QVBoxLayout()
        box.setSpacing(2)
        box.addWidget(label(cfg.t("fimple_export_title"), size=18, bold=True))
        box.addWidget(label(instance.id, obj="Hint"))
        head.addLayout(box, 1)
        root.addLayout(head)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        self.loading_page = QWidget()
        lp = QVBoxLayout(self.loading_page)
        lp.setContentsMargins(0, 0, 0, 0)
        lp.setSpacing(10)
        lp.addStretch(1)
        self.analyze_label = label(cfg.t("fimple_analyzing"), size=13,
                                   color=theme.TEXT_DIM)
        self.analyze_label.setAlignment(Qt.AlignCenter)
        lp.addWidget(self.analyze_label)
        self.progress_row = ProgressRow(self.loading_page)
        self._wire_progress_row(self.progress_row)
        self.progress_row.set(_stage_text("hash_mods", "analyze"), 0)
        lp.addWidget(self.progress_row)
        lp.addStretch(2)
        self.stack.addWidget(self.loading_page)

        self.options_page = ScrollArea()
        content = QWidget()
        content.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        op = QVBoxLayout(content)
        op.setContentsMargins(0, 0, 4, 0)
        op.setSpacing(10)

        op.addWidget(label(cfg.t("fimple_name"), size=12, color=theme.TEXT_DIM,
                           bold=True))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(cfg.t("fimple_name_placeholder"))
        self.name_edit.setText(instance.id)
        self.name_edit.textChanged.connect(self._on_name_changed)
        op.addWidget(self.name_edit)
        self.name_error = label(cfg.t("fimple_name_required"), size=11,
                                color=theme.DANGER)
        self.name_error.setVisible(False)
        op.addWidget(self.name_error)

        op.addWidget(label(cfg.t("fimple_description"), size=12,
                           color=theme.TEXT_DIM, bold=True))
        self.desc_edit = QLineEdit()
        self.desc_edit.setPlaceholderText(cfg.t("fimple_description_placeholder"))
        op.addWidget(self.desc_edit)

        self.meta_card = FlatCard()
        ml = QVBoxLayout(self.meta_card)
        ml.setContentsMargins(14, 11, 14, 11)
        ml.setSpacing(5)
        self.meta_title = label("", size=14, bold=True, wrap=True)
        self.meta_line = label("", size=12, color=theme.TEXT_DIM, wrap=True)
        self.meta_java = label("", size=11, color=theme.TEXT_MUTED)
        ml.addWidget(self.meta_title)
        ml.addWidget(self.meta_line)
        ml.addWidget(self.meta_java)
        op.addWidget(self.meta_card)

        self.summary_card = FlatCard()
        sl = QVBoxLayout(self.summary_card)
        sl.setContentsMargins(14, 11, 14, 11)
        sl.setSpacing(5)
        sl.addWidget(label(cfg.t("fimple_summary_title"), size=13, bold=True))
        self.summary_counts = label("", size=12, color=theme.TEXT_DIM, wrap=True)
        self.size_label = label("", size=12, bold=True)
        sl.addWidget(self.summary_counts)
        sl.addWidget(self.size_label)
        op.addWidget(self.summary_card)

        self.modrinth_card = FlatCard()
        mcl = QVBoxLayout(self.modrinth_card)
        mcl.setContentsMargins(14, 10, 14, 10)
        mcl.setSpacing(4)
        self.modrinth_cb = RoundCheckBox("")
        self.modrinth_cb.toggled.connect(self._on_modrinth_toggled)
        mcl.addWidget(self.modrinth_cb)
        self.modrinth_hint = label("", size=11, color=theme.TEXT_MUTED, wrap=True)
        mcl.addWidget(self.modrinth_hint)
        op.addWidget(self.modrinth_card)

        self.local_card = FlatCard()
        lcl = QVBoxLayout(self.local_card)
        lcl.setContentsMargins(14, 10, 14, 10)
        lcl.setSpacing(4)
        self.local_cb = RoundCheckBox("")
        self.local_cb.toggled.connect(self._on_local_toggled)
        lcl.addWidget(self.local_cb)
        self.local_hint = label("", size=11, color=theme.TEXT_MUTED, wrap=True)
        lcl.addWidget(self.local_hint)
        op.addWidget(self.local_card)

        self.warn_card = FlatCard()
        wl = QVBoxLayout(self.warn_card)
        wl.setContentsMargins(14, 10, 14, 10)
        wl.setSpacing(5)
        wl.addWidget(label(cfg.t("fimple_warnings_title"), size=12, bold=True,
                           color=theme.WARNING))
        self.warn_scroll = ScrollArea()
        self.warn_scroll.setMinimumHeight(38)
        self.warn_scroll.setMaximumHeight(98)
        wl.addWidget(self.warn_scroll)
        self.warn_card.setVisible(False)
        op.addWidget(self.warn_card)

        self.incomplete_label = label("", size=12, color=theme.WARNING, wrap=True)
        self.incomplete_label.setVisible(False)
        op.addWidget(self.incomplete_label)

        self.option_status = label("", size=12, color=theme.WARNING, wrap=True)
        self.option_status.setVisible(False)
        op.addWidget(self.option_status)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        self.cancel_btn = GhostButton(cfg.t("cancel"))
        self.cancel_btn.clicked.connect(self.reject)
        self.export_btn = PrimaryButton(cfg.t("fimple_export_button"))
        self.export_btn.set_accent_icon("upload", 15)
        self.export_btn.clicked.connect(self._export)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.export_btn)
        op.addLayout(buttons)

        self.options_page.body.addWidget(content, 0, Qt.AlignTop)
        self.stack.addWidget(self.options_page)

        self.exporting_page = QWidget()
        ep = QVBoxLayout(self.exporting_page)
        ep.setContentsMargins(0, 0, 0, 0)
        ep.setSpacing(10)
        ep.addStretch(1)
        self.export_progress = ProgressRow(self.exporting_page)
        self._wire_progress_row(self.export_progress)
        self.export_progress.set(_stage_text("prepare", "export"), 0)
        ep.addWidget(self.export_progress)
        ep.addStretch(2)
        self.stack.addWidget(self.exporting_page)

        self.stack.setCurrentWidget(self.loading_page)
        self._start_analysis()

    def _start_analysis(self) -> None:
        self._phase = "analyzing"
        self._stage_key = "hash_mods"
        self._percent = 0
        self.progress_row.set(_stage_text(self._stage_key, "analyze"), 0)
        self.stack.setCurrentWidget(self.loading_page)
        self.resize(640, 340)
        inst = self.instance

        def work(ctx):
            try:
                return fimple.analyze_export(
                    inst,
                    progress=lambda p: ctx.progress(0, 0, p),
                    status=lambda key: ctx.status(key),
                    cancelled=lambda: ctx.is_cancelled,
                )
            except fimple.OperationCancelled:
                return None

        self._run_async(work, on_progress=self._on_progress,
                        on_status=self._on_status)

    def _on_progress(self, _downloaded, _total, percent) -> None:
        if self._cancel_requested:
            return
        self._percent = max(0, min(100, int(percent)))
        row = (self.progress_row if self._phase == "analyzing"
               else self.export_progress)
        mode = "analyze" if self._phase == "analyzing" else "export"
        row.set(_stage_text(self._stage_key, mode), self._percent)

    def _on_status(self, key: str) -> None:
        self._stage_key = str(key or "")
        if self._cancel_requested:
            return
        row = (self.progress_row if self._phase == "analyzing"
               else self.export_progress)
        mode = "analyze" if self._phase == "analyzing" else "export"
        row.set(_stage_text(self._stage_key, mode), self._percent)

    def _on_cancelling(self) -> None:
        row = (self.progress_row if self._phase == "analyzing"
               else self.export_progress)
        row.set(get_config().t("fimple_cancelling"), -1)
        row.cancel_btn.setEnabled(False)

    def _populate(self, analysis: fimple.ExportAnalysis) -> None:
        cfg = get_config()
        self.name_edit.setText(analysis.name or self.instance.id)
        self.name_error.setVisible(False)

        loader_text = _format_loader(analysis.loader, analysis.loader_version)
        self.meta_title.setText(
            cfg.t("fimple_export_meta", analysis.mc_version, loader_text))
        self.meta_line.setText(
            cfg.t("fimple_exact_version", analysis.version_id or "—"))
        if analysis.java_version:
            self.meta_java.setText(f"Java {analysis.java_version}")
            self.meta_java.setVisible(True)
        else:
            self.meta_java.setVisible(False)

        modrinth_mods = analysis.modrinth_mods
        self.modrinth_cb.blockSignals(True)
        self.modrinth_cb.setText(
            cfg.t("fimple_modrinth_option", len(modrinth_mods)))
        self.modrinth_cb.setEnabled(bool(modrinth_mods))
        self.modrinth_cb.setChecked(bool(modrinth_mods))
        self.modrinth_cb.blockSignals(False)
        if modrinth_mods:
            self.modrinth_hint.setText(cfg.t("fimple_modrinth_hint"))
            self.modrinth_hint.setToolTip(
                "\n".join(m.display_name for m in modrinth_mods))
        else:
            self.modrinth_hint.setText(cfg.t("fimple_modrinth_none"))
            self.modrinth_hint.setToolTip("")

        others = analysis.other_mods
        self.local_cb.blockSignals(True)
        self.local_cb.setEnabled(bool(others))
        self.local_cb.setChecked(bool(others))
        self.local_cb.blockSignals(False)

        warnings = list(analysis.warnings)
        for mod in analysis.mods:
            if mod.error:
                warnings.insert(0, cfg.t("fimple_mod_error_warning",
                                         mod.filename, mod.error))
        _clear_layout(self.warn_scroll.body)
        if warnings:
            for text in warnings:
                w = label(f"• {text}", size=11, color=theme.TEXT_DIM, wrap=True)
                w.setTextInteractionFlags(Qt.TextSelectableByMouse)
                self.warn_scroll.body.addWidget(w)
            self.warn_scroll.body.addStretch(1)
            self.warn_card.setVisible(True)
        else:
            self.warn_card.setVisible(False)

        self._update_local_ui()
        self._update_summary()

    def _local_eligible(self) -> List[fimple.ExportMod]:
        if self.analysis is None:
            return []
        if self.modrinth_cb.isChecked():
            return list(self.analysis.other_mods)
        return list(self.analysis.mods)

    def _on_modrinth_toggled(self, _checked: bool) -> None:
        if self.analysis is None:
            return
        self._update_local_ui()
        self._update_summary()

    def _on_local_toggled(self, _checked: bool) -> None:
        if self.analysis is None:
            return
        self._update_summary()

    def _update_local_ui(self) -> None:
        cfg = get_config()
        eligible = self._local_eligible()
        self.local_cb.setText(cfg.t("fimple_local_option", len(eligible)))
        if not eligible:
            if self.local_cb.isChecked():
                self.local_cb.blockSignals(True)
                self.local_cb.setChecked(False)
                self.local_cb.blockSignals(False)
            self.local_cb.setEnabled(False)
            self.local_hint.setText(cfg.t("fimple_local_none"))
            self.local_hint.setToolTip("")
            return
        if not self.local_cb.isEnabled():
            self.local_cb.blockSignals(True)
            self.local_cb.setChecked(True)
            self.local_cb.blockSignals(False)
        self.local_cb.setEnabled(True)
        names = [m.display_name for m in eligible]
        self.local_hint.setText(cfg.t("fimple_local_list", _names_summary(names)))
        self.local_hint.setToolTip("\n".join(names))

    def _update_summary(self) -> None:
        analysis = self.analysis
        if analysis is None:
            return
        cfg = get_config()
        inc_m = self.modrinth_cb.isChecked() and self.modrinth_cb.isEnabled()
        eligible = analysis.other_mods if inc_m else list(analysis.mods)
        inc_l = (self.local_cb.isChecked() and self.local_cb.isEnabled()
                 and bool(eligible))
        mods_count = (len(analysis.modrinth_mods) if inc_m else 0)
        if inc_l:
            mods_count += len(eligible)
        self.summary_counts.setText(cfg.t(
            "fimple_summary_counts", mods_count, analysis.config_count,
            analysis.resourcepack_count, analysis.shaderpack_count,
            analysis.extra_file_count))
        size = fimple.estimate_export_size(analysis, inc_m, inc_l)
        self.size_label.setText(
            cfg.t("fimple_estimated_size", utils.human_size(size)))
        omitted = max(0, len(analysis.mods) - mods_count)
        if omitted:
            self.incomplete_label.setText(
                cfg.t("fimple_incomplete_warning", omitted))
            self.incomplete_label.setVisible(True)
        else:
            self.incomplete_label.setVisible(False)

    def _on_name_changed(self, text: str) -> None:
        if text.strip():
            self.name_error.setVisible(False)

    def _set_option_status(self, text: str, color: str = "") -> None:
        if not text:
            self.option_status.setVisible(False)
            self.option_status.setText("")
            return
        from PySide6.QtGui import QColor

        c = QColor(color or theme.WARNING).name()
        self.option_status.setStyleSheet(
            f"color:{c};background:transparent;")
        self.option_status.setText(text)
        self.option_status.setVisible(True)

    def _export(self) -> None:
        cfg = get_config()
        analysis = self.analysis
        if analysis is None:
            return
        name = self.name_edit.text().strip()
        if not name:
            self.name_error.setText(cfg.t("fimple_name_required"))
            self.name_error.setVisible(True)
            self.name_edit.setFocus()
            return
        self.name_error.setVisible(False)
        self._set_option_status("")
        inc_m = self.modrinth_cb.isChecked() and self.modrinth_cb.isEnabled()
        inc_l = self.local_cb.isChecked() and self.local_cb.isEnabled()
        try:
            plan = fimple.resolve_export_selection(analysis, inc_m, inc_l)
        except fimple.FimpleError as exc:
            self._set_option_status(str(exc), theme.DANGER)
            return
        if plan.incomplete:
            ok = dialogs.confirm(
                self,
                cfg.t("fimple_incomplete_confirm", len(plan.omitted_mods)),
                cfg.t("fimple_warnings_title"),
                yes_text=cfg.t("fimple_export_button"),
                no_text=cfg.t("cancel"),
                kind="warning",
            )
            if not ok:
                return
        downloads = QStandardPaths.writableLocation(
            QStandardPaths.DownloadLocation) or str(Path.home())
        default_path = str(Path(downloads) / _safe_export_filename(name))
        selected, _ = QFileDialog.getSaveFileName(
            self, cfg.t("fimple_export_save_title"), default_path,
            f"{cfg.t('fimple_export_file_dialog')} (*.fimple)")
        if not selected:
            return
        destination = Path(selected)
        if not destination.name.lower().endswith(fimple.EXTENSION):
            destination = destination.with_name(destination.name + fimple.EXTENSION)
        self.plan = plan
        self._start_export(plan, destination, name,
                           self.desc_edit.text().strip())

    def _start_export(self, plan: fimple.ExportPlan, destination: Path,
                      name: str, description: str) -> None:
        cfg = get_config()
        self._phase = "exporting"
        self._stage_key = "prepare"
        self._percent = 0
        self.export_progress.set(_stage_text("prepare", "export"), 0)
        self.stack.setCurrentWidget(self.exporting_page)
        self.resize(640, 300)

        def work(ctx):
            try:
                return fimple.export_package(
                    plan, destination, name, description,
                    progress=lambda p: ctx.progress(0, 0, p),
                    status=lambda key: ctx.status(key),
                    cancelled=lambda: ctx.is_cancelled,
                )
            except fimple.OperationCancelled:
                return None

        self._run_async(work, on_progress=self._on_progress,
                        on_status=self._on_status)

    def _finish_ok(self, result) -> None:
        if self._phase == "analyzing":
            if result is None:
                self._force_reject()
                return
            self.analysis = result
            self._populate(result)
            self.stack.setCurrentWidget(self.options_page)
            self.resize(680, 640)
            return
        if result is None:
            self._finish_cancelled()
            return
        self.exported_path = Path(result)
        self.accept()

    def _finish_error(self, message: str) -> None:
        cfg = get_config()
        if self._phase == "analyzing":
            dialogs.error(self, message, cfg.t("fimple_export_title"))
            self._force_reject()
            return
        dialogs.error(self, message, cfg.t("fimple_export_title"))
        self._phase = "options"
        self._set_option_status("")
        self.stack.setCurrentWidget(self.options_page)
        self.resize(680, 640)

    def _finish_cancelled(self) -> None:
        cfg = get_config()
        if self._phase == "analyzing" or self._close_after_cancel:
            self._force_reject()
            return
        self._phase = "options"
        self.stack.setCurrentWidget(self.options_page)
        self.resize(680, 640)
        self._set_option_status(cfg.t("fimple_export_cancelled"), theme.WARNING)


class ImportPreviewDialog(_AsyncDialog):
    def __init__(self, package_path, parent=None):
        super().__init__(parent)
        cfg = get_config()
        self.package_path = Path(package_path)
        self.info: Optional[fimple.PackageInfo] = None
        self.instance_id = ""
        self.error_message = ""
        self.cancelled = False
        self._content_page: Optional[ScrollArea] = None

        self.setWindowTitle(cfg.t("fimple_import_title"))
        self.setMinimumWidth(560)
        self.resize(560, 260)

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
        box.addWidget(label(cfg.t("fimple_import_title"), size=18, bold=True))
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
        self.progress_row.set(cfg.t("fimple_preview_loading"), -1)
        lp.addWidget(self.progress_row)
        lp.addStretch(2)
        self.stack.addWidget(self.loading_page)
        self.stack.setCurrentWidget(self.loading_page)

        self._start_inspect()

    def _start_inspect(self) -> None:
        package = self.package_path

        def work(ctx):
            try:
                return fimple.inspect_package(
                    package, deep=False,
                    cancelled=lambda: ctx.is_cancelled,
                )
            except fimple.OperationCancelled:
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
        self._content_page = self._build_content(result)
        self.stack.addWidget(self._content_page)
        self.stack.setCurrentWidget(self._content_page)
        self.resize(680, 500)

    def _finish_cancelled(self) -> None:
        self.cancelled = True
        self._force_reject()

    def _finish_error(self, message: str) -> None:
        self.error_message = message
        dialogs.error(self, message, get_config().t("fimple_import_title"))
        self._force_reject()

    def _build_content(self, info: fimple.PackageInfo) -> ScrollArea:
        cfg = get_config()
        accent_name = cfg.get("accent", "blue")
        accent = theme.accent(accent_name)
        scroll = ScrollArea()
        content = QWidget()
        content.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(10)

        lay.addWidget(label(info.name, size=20, bold=True, wrap=True))
        desc_text = info.description or cfg.t("fimple_preview_subtitle")
        desc = label(desc_text, size=12, color=theme.TEXT_DIM, wrap=True)
        desc.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(desc)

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
        exact = label(
            cfg.t("fimple_exact_version",
                  info.version_id or info.expected_version_id or "—"),
            size=11, color=theme.TEXT_MUTED, wrap=True)
        ml.addWidget(exact)
        ml.addWidget(label(
            cfg.t("fimple_preview_mods_count", info.mod_count,
                  info.modrinth_count, info.archive_mod_count),
            size=12, color=theme.TEXT_DIM, wrap=True))
        ml.addWidget(label(
            cfg.t("fimple_preview_files_count", info.file_count,
                  info.config_count, info.resourcepack_count,
                  info.shaderpack_count, info.extra_file_count),
            size=12, color=theme.TEXT_DIM, wrap=True))
        lay.addWidget(meta_card)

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
        self._validate_name()
        return scroll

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
        self.accept()


class ImportProgressDialog(_AsyncDialog):
    def __init__(self, parent=None, *, package_path=None, instance_id: str = "",
                 subtitle: str = "", mode: str = "import", instance=None):
        super().__init__(parent)
        cfg = get_config()
        self.mode = mode if mode in ("import", "retry") else "import"
        self.package_path = str(package_path) if package_path is not None else ""
        self.instance = instance
        self.instance_id = instance_id
        self.result_data: Optional[fimple.ImportResult] = None
        self.retry_result: Optional[fimple.RetryResult] = None
        self.error_message = ""
        self.cancelled = False
        self.failures: List[fimple.ImportFailure] = []
        self._worker_mode = self.mode
        self._initial_failure_count = 0
        self._stage_key = "verify" if self.mode == "import" else "retry"
        self._percent = 0

        if self.mode == "retry":
            self.instance_id = (getattr(instance, "id", "") or
                                str(instance_id or ""))
            inst_path = getattr(instance, "path", None)
            if inst_path is not None:
                self._initial_failure_count = len(
                    fimple.load_import_failures(inst_path))
            self._load_subtitle = cfg.t("fimple_retry_subtitle",
                                        self.instance_id or "—")
            title_key = "fimple_retry_title"
            glyph = "refresh"
        else:
            self._load_subtitle = subtitle or Path(self.package_path).name
            title_key = "fimple_import_title"
            glyph = "download"

        self.setWindowTitle(cfg.t(title_key))
        self.setMinimumWidth(580)
        self.resize(640, 240)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(12)

        accent = theme.accent(cfg.get("accent", "blue"))
        head = QHBoxLayout()
        head.setSpacing(12)
        ico = QLabel()
        ico.setPixmap(icons.make_pixmap(glyph, accent, 28))
        head.addWidget(ico, 0, Qt.AlignTop)
        box = QVBoxLayout()
        box.setSpacing(2)
        box.addWidget(label(cfg.t(title_key), size=18, bold=True))
        self.subtitle_label = label(self._load_subtitle, obj="Hint", wrap=True)
        box.addWidget(self.subtitle_label)
        head.addLayout(box, 1)
        root.addLayout(head)

        self.progress = ProgressRow(self)
        self._wire_progress_row(self.progress)
        self.progress.set(_stage_text(self._stage_key, "import"), 0)
        root.addWidget(self.progress)

        self.problem_card = FlatCard()
        pl = QVBoxLayout(self.problem_card)
        pl.setContentsMargins(14, 12, 14, 12)
        pl.setSpacing(7)
        self.problem_title = label("", size=13, bold=True,
                                   color=theme.WARNING, wrap=True)
        self.problem_hint = label(cfg.t("fimple_problem_hint"), size=12,
                                  color=theme.TEXT_DIM, wrap=True)
        pl.addWidget(self.problem_title)
        pl.addWidget(self.problem_hint)
        self.problem_scroll = ScrollArea()
        pl.addWidget(self.problem_scroll)
        self.problem_card.setVisible(False)
        root.addWidget(self.problem_card)

        root.addStretch(1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        self.cancel_btn = GhostButton(cfg.t("cancel"))
        self.cancel_btn.clicked.connect(self.cancel_current)
        self.close_btn = GhostButton(cfg.t("close"))
        self.close_btn.clicked.connect(self._close_done)
        self.retry_btn = PrimaryButton("")
        self.retry_btn.set_accent_icon("refresh", 15)
        self.retry_btn.clicked.connect(self._start_retry)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.close_btn)
        buttons.addWidget(self.retry_btn)
        root.addLayout(buttons)
        self.close_btn.setVisible(False)
        self.retry_btn.setVisible(False)

        if self.mode == "retry":
            self._start_retry()
        else:
            self._start_import()

    def _start_import(self) -> None:
        cfg = get_config()
        self.cancelled = False
        self.error_message = ""
        self._worker_mode = "import"
        self._stage_key = "verify"
        self._percent = 0
        self.progress.set(_stage_text("verify", "import"), 0)
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setVisible(True)
        self.close_btn.setVisible(False)
        self.retry_btn.setVisible(False)
        self.problem_card.setVisible(False)
        self.resize(640, 240)
        package = self.package_path
        instance_id = self.instance_id

        def work(ctx):
            try:
                return fimple.import_package(
                    package, instance_id=instance_id,
                    progress=lambda p: ctx.progress(0, 0, p),
                    status=lambda key: ctx.status(key),
                    cancelled=lambda: ctx.is_cancelled,
                )
            except fimple.OperationCancelled:
                return None

        self._run_async(work, on_progress=self._on_progress,
                        on_status=self._on_status)

    def _start_retry(self) -> None:
        self.cancelled = False
        self.error_message = ""
        self._worker_mode = "retry"
        self._stage_key = "retry"
        self._percent = 0
        self._initial_failure_count = len(self.failures)
        self.problem_card.setVisible(False)
        self.progress.set(_stage_text("retry", "import"), 0)
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setVisible(True)
        self.close_btn.setVisible(False)
        self.retry_btn.setVisible(False)
        self.resize(640, 240)
        target = self._target_instance()

        def work(ctx):
            try:
                return fimple.retry_failed_mods(
                    target,
                    progress=lambda p: ctx.progress(0, 0, p),
                    status=lambda key: ctx.status(key),
                    cancelled=lambda: ctx.is_cancelled,
                )
            except fimple.OperationCancelled:
                return None

        self._run_async(work, on_progress=self._on_progress,
                        on_status=self._on_status)

    def _target_instance(self):
        if self.mode == "import" and self.result_data is not None:
            return self.result_data.instance
        if self.instance is not None:
            return self.instance
        return self.instance_id

    def _instance_path(self) -> Optional[Path]:
        for obj in (self.instance,
                    self.result_data.instance if self.result_data else None):
            if obj is None:
                continue
            p = getattr(obj, "path", None)
            if p is not None:
                return Path(p)
        if self.instance_id:
            return paths.instances_dir() / self.instance_id
        return None

    def _on_progress(self, _downloaded, _total, percent) -> None:
        if self._cancel_requested:
            return
        self._percent = max(0, min(100, int(percent)))
        self.progress.set(_stage_text(self._stage_key, "import"),
                          self._percent)

    def _on_status(self, key: str) -> None:
        self._stage_key = str(key or "")
        if self._cancel_requested:
            return
        self.progress.set(_stage_text(self._stage_key, "import"),
                          self._percent)

    def _on_cancelling(self) -> None:
        self.progress.set(get_config().t("fimple_cancelling"), -1)
        self.progress.cancel_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        self.retry_btn.setEnabled(False)
        self.close_btn.setEnabled(False)

    def _failure_row(self, failure: fimple.ImportFailure) -> QWidget:
        cfg = get_config()
        card = FlatCard()
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(3)
        name = ElidedLabel(failure.display_name, size=12, bold=True)
        name.setToolTip(f"{failure.display_name} · {failure.filename}")
        lay.addWidget(name)
        err = label(failure.error or "—", size=11, color=theme.DANGER,
                    wrap=True)
        err.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(err)
        card.setToolTip(cfg.t("fimple_mod_modrinth_tip", failure.project_id,
                              failure.version_id))
        return card

    def _show_problems(self, failures: List[fimple.ImportFailure],
                       *, initial_import: bool) -> None:
        cfg = get_config()
        self.failures = list(failures)
        self.problem_title.setText(
            cfg.t("fimple_problem_mods", len(self.failures)))
        self.problem_hint.setText(cfg.t("fimple_problem_hint"))
        _clear_layout(self.problem_scroll.body)
        for failure in self.failures:
            self.problem_scroll.body.addWidget(self._failure_row(failure))
        self.problem_scroll.body.addStretch(1)
        n = len(self.failures)
        rows_h = min(250, max(62, n * 56 + max(0, n - 1) * 12 + 4))
        self.problem_scroll.setFixedHeight(rows_h)
        self.problem_card.setVisible(True)
        self.cancel_btn.setVisible(False)
        self.close_btn.setVisible(True)
        self.close_btn.setEnabled(True)
        self.retry_btn.setVisible(True)
        self.retry_btn.setEnabled(True)
        self.retry_btn.setText(cfg.t("fimple_retry_mods", n))
        if initial_import:
            self.progress.set_done(cfg.t("fimple_problem_stage"))
        else:
            self.progress.set_done(cfg.t("fimple_retry_partial", n))
        self.resize(680, max(380, min(720, 360 + rows_h)))

    def _close_done(self) -> None:
        self.accept()

    def _finish_ok(self, result) -> None:
        if self._worker_mode == "import":
            if result is None:
                self._finish_cancelled()
                return
            self.result_data = result
            if result.failures:
                self._show_problems(result.failures, initial_import=True)
            else:
                self.accept()
            return
        if result is None:
            self._finish_cancelled()
            return
        self.retry_result = result
        if result.failures:
            self._show_problems(result.failures, initial_import=False)
        else:
            self.accept()

    def _finish_error(self, message: str) -> None:
        self.error_message = message
        dialogs.error(self, message, self.windowTitle())
        self._force_reject()

    def _finish_cancelled(self) -> None:
        cfg = get_config()
        if self._worker_mode == "import":
            self.cancelled = True
            self._force_reject()
            return
        inst_path = self._instance_path()
        failures = (fimple.load_import_failures(inst_path)
                    if inst_path is not None else [])
        self.failures = list(failures)
        fixed = max(0, self._initial_failure_count - len(failures))
        self.retry_result = fimple.RetryResult(
            instance_id=self.instance_id, fixed=fixed,
            failures=list(failures))
        if not failures:
            self.cancelled = False
            self.accept()
            return
        self.cancelled = True
        if self._close_after_cancel:
            self._force_reject()
            return
        self._show_problems(failures, initial_import=False)
        self.progress.set_done(cfg.t("fimple_retry_cancelled"))
