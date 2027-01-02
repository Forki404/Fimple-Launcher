from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import (QEasingCurve, QEvent, QObject, QPoint, QPointF,
                            QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer,
                            Signal, Property)
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QIcon, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGraphicsOpacityEffect,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
                               QSizePolicy, QSlider, QTabBar, QTabWidget, QVBoxLayout,
                               QWidget)

from ..config import get_config
from . import icons, theme

_IMAGE_DATA_CACHE: dict[str, bytes] = {}


def label(text: str = "", obj: str = "", size: int = 13, color: Optional[str] = None,
          bold: bool = False, wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if obj:
        lab.setObjectName(obj)
    font = theme.ui_font(size, 700 if bold else 400)
    if color:
        from PySide6.QtGui import QColor as QC
        c = QC(color)
        lab.setStyleSheet(f"color:{c.name()}; background:transparent;")
    lab.setFont(font)
    if wrap:
        lab.setWordWrap(True)
    return lab


def title(text: str) -> QLabel:
    lab = label(text, size=26, bold=True)
    return lab


def divider() -> QFrame:
    f = QFrame()
    f.setObjectName("Divider")
    f.setFixedHeight(1)
    return f


def elide(text: str, width: int, font: Optional[QFont] = None) -> str:
    fm = QFontMetrics(font or ui_font(13))
    return fm.elidedText(text or "", Qt.ElideRight, max(20, width))


def hline() -> QFrame:
    return divider()


def spacer(h: int = 0, w: int = 0) -> QWidget:
    wgt = QWidget()
    if h:
        wgt.setFixedHeight(h)
    if w:
        wgt.setFixedWidth(w)
    if not h and not w:
        wgt.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
    return wgt


class ElidedLabel(QLabel):
    def __init__(self, text: str = "", size: int = 13, color: Optional[str] = None,
                 bold: bool = False, parent=None):
        super().__init__(parent)
        self._full = text
        self.setFont(theme.ui_font(size, 700 if bold else 400))
        if color:
            self.setStyleSheet(f"color:{color};background:transparent;")
        self.setText(text)

    def setText(self, text: str) -> None:
        self._full = text or ""
        self._apply()

    def full_text(self) -> str:
        return self._full

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._apply()

    def _apply(self) -> None:
        super().setText(QFontMetrics(self.font()).elidedText(
            self._full, Qt.ElideRight, max(20, self.width() - 2)))
        if self.toolTip() != self._full and self._full:
            self.setToolTip(self._full)


class Card(QFrame):
    clicked = Signal()

    def __init__(self, parent=None, selected: bool = False, clickable: bool = True):
        super().__init__(parent)
        self.setObjectName("CardSelected" if selected else "Card")
        self._selected = selected
        self._clickable = clickable
        self._hover = False
        self.setCursor(Qt.PointingHandCursor if clickable else Qt.ArrowCursor)

    def set_selected(self, sel: bool) -> None:
        self._selected = sel
        self.setObjectName("CardSelected" if sel else "Card")
        self.style().unpolish(self)
        self.style().polish(self)

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._clickable and e.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(e)


class FlatCard(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("CardFlat")


class PrimaryButton(QPushButton):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setObjectName("Primary")
        self.setCursor(Qt.PointingHandCursor)
        self.setFont(theme.ui_font(13, 700))
        self._accent_icon = ""
        self._accent_icon_size = 16

    def set_accent_icon(self, icon_name: str, size: int = 16) -> None:
        self._accent_icon = icon_name
        self._accent_icon_size = size
        self._refresh_icon()

    def _refresh_icon(self) -> None:
        name = getattr(self, "_accent_icon", "")
        if not name:
            return
        accent_name = get_config().get("accent", "blue")
        color = (theme.on_accent(accent_name) if self.isEnabled()
                 else theme.TEXT_MUTED)
        self.setIcon(icons.make_icon(name, color,
                                     getattr(self, "_accent_icon_size", 16)))

    def refresh_accent(self) -> None:
        self._refresh_icon()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.EnabledChange:
            self._refresh_icon()


class GhostButton(QPushButton):
    def __init__(self, text: str = "", parent=None, icon_name: str = ""):
        super().__init__(text, parent)
        self.setObjectName("Ghost")
        self.setCursor(Qt.PointingHandCursor)
        if icon_name:
            self.setIcon(icons.make_icon(icon_name, theme.TEXT_DIM, 16))
        self.setFont(theme.ui_font(12, 600))


class IconButton(QPushButton):
    def __init__(self, icon_name: str = "", color: str = "", size: int = 36,
                 parent=None, tip: str = ""):
        super().__init__(parent)
        self._icon_name = icon_name
        self._color = color or theme.TEXT_DIM
        self._icon_size = max(12, int(size * 0.55))
        self.setFixedSize(size, size)
        self.setIcon(icons.make_icon(icon_name, self._color, self._icon_size))
        self.setIconSize(QSize(self._icon_size, self._icon_size))
        self.setFlat(True)
        self.setCursor(Qt.PointingHandCursor)
        hover_radius = 0 if theme.is_minecraft() else 8
        self.setStyleSheet("QPushButton{background:transparent;border:none;}"
                           f"QPushButton:hover{{background:{theme.CARD_HOVER};"
                           f"border-radius:{hover_radius}px;}}")
        if tip:
            self.setToolTip(tip)

    def set_color(self, color: str) -> None:
        self._color = color
        self.setIcon(icons.make_icon(self._icon_name, color, self._icon_size))
        self.setIconSize(QSize(self._icon_size, self._icon_size))


class Chip(QPushButton):
    def __init__(self, text: str, parent=None, checkable: bool = True):
        super().__init__(text, parent)
        self.setObjectName("Chip")
        self.setCheckable(checkable)
        self.setCursor(Qt.PointingHandCursor)
        self.setFont(theme.ui_font(12, 600))


class ComboBox(QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        self._arrow_progress = 0.0
        self._popup_open = False
        self._arrow_anim = QPropertyAnimation(self, b"arrowProgress", self)
        self._arrow_anim.setDuration(180)
        self._arrow_anim.setEasingCurve(QEasingCurve.OutCubic)

    def get_arrow_progress(self) -> float:
        return self._arrow_progress

    def set_arrow_progress(self, value: float) -> None:
        self._arrow_progress = max(0.0, min(1.0, float(value)))
        self.update()

    arrowProgress = Property(float, get_arrow_progress, set_arrow_progress)

    def _animate_arrow(self, opened: bool) -> None:
        self._arrow_anim.stop()
        self._arrow_anim.setStartValue(self._arrow_progress)
        self._arrow_anim.setEndValue(1.0 if opened else 0.0)
        self._arrow_anim.start()

    def showPopup(self) -> None:
        self._popup_open = True
        self._animate_arrow(True)
        super().showPopup()

    def hidePopup(self) -> None:
        self._popup_open = False
        self._animate_arrow(False)
        super().hidePopup()

    def wheelEvent(self, event):
        event.ignore()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        active = self.underMouse() or self.hasFocus() or self._popup_open
        color = theme.accent(get_config().get("accent", "blue")) if active else theme.TEXT_DIM
        pen = QPen(QColor(color))
        pen.setWidthF(1.6)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        cx = self.width() - 17
        cy = self.height() / 2 + 0.25
        p.translate(cx, cy)
        p.rotate(180.0 * self._arrow_progress)
        p.drawPolyline([QPointF(-4, -2.25), QPointF(0, 2.25),
                        QPointF(4, -2.25)])
        p.end()

    def refresh_accent(self) -> None:
        self.update()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()


class Slider(QSlider):
    def wheelEvent(self, event):
        event.ignore()


class TabBar(QTabBar):
    def wheelEvent(self, event):
        event.ignore()


class TabWidget(QTabWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTabBar(TabBar(self))


class Avatar(QWidget):
    def __init__(self, size: int = 30, parent=None):
        super().__init__(parent)
        self._size = size
        self._pix: Optional[QPixmap] = None
        self._letter = "?"
        self.setFixedSize(size, size)

    def set_size(self, size: int) -> None:
        self._size = size
        self.setFixedSize(size, size)
        self.update()

    def set_image(self, path: Optional[Path]) -> None:
        if path and Path(path).exists():
            pm = QPixmap(str(path))
            self._pix = pm if not pm.isNull() else None
        else:
            self._pix = None
        self.update()

    def set_name(self, name: str) -> None:
        name = (name or "?").strip()
        self._letter = (name[0].upper() if name else "?")
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        d = self._size
        box = QRectF(0, 0, d - 1, d - 1)

        if self._pix is not None:
            scaled = self._pix.scaled(
                QSize(d, d), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            p.drawPixmap(0, 0, scaled)
        elif theme.is_minecraft():
            hue = sum(ord(c) for c in self._letter) % 360
            p.fillRect(box, QColor.fromHsv(hue, 110, 150))
            p.setPen(QPen(QColor(theme.OUTLINE), 2.0))
            p.setBrush(Qt.NoBrush)
            p.drawRect(box.adjusted(1.0, 1.0, -1.0, -1.0))
            f = QFont(theme.ui_font(0, 700))
            f.setPixelSize(int(d * 0.46))
            p.setFont(f)
            p.setPen(QColor("#ffffff"))
            p.drawText(box, Qt.AlignCenter, self._letter)
        else:
            hue = sum(ord(c) for c in self._letter) % 360
            top = QColor.fromHsv(hue, 90, 150)
            bottom = QColor.fromHsv((hue + 40) % 360, 110, 105)
            grad = QLinearGradient(0, 0, d, d)
            grad.setColorAt(0.0, top)
            grad.setColorAt(1.0, bottom)
            p.setBrush(grad)
            p.setPen(QPen(QColor(theme.mix(theme.BORDER_LIGHT, theme.BG, 0.3)), 1.0))
            p.drawEllipse(box.adjusted(0.5, 0.5, -0.5, -0.5))

            f = QFont(theme.ui_font(0, 700))
            f.setPixelSize(int(d * 0.46))
            p.setFont(f)
            p.setPen(QColor("#ffffff"))
            p.drawText(box, Qt.AlignCenter, self._letter)
        p.end()


class RoundCheckBox(QCheckBox):
    SIZE = 22
    GAP = 9

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._accent_name = get_config().get("accent", "blue")
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(self.SIZE)
        self.setStyleSheet(
            f"QCheckBox{{color:{theme.TEXT};spacing:{self.GAP}px;}}"
            f"QCheckBox::indicator{{width:{self.SIZE}px;height:{self.SIZE}px;"
            "border:none;background:transparent;}"
            f"QCheckBox:disabled{{color:{theme.TEXT_MUTED};}}")
        self.setAttribute(Qt.WA_Hover, True)

    def sizeHint(self) -> QSize:
        h = self.SIZE
        w = h + self.GAP + self.fontMetrics().horizontalAdvance(self.text())
        return QSize(w, h)

    def _paint_minecraft(self, p: QPainter) -> None:
        p.setRenderHint(QPainter.Antialiasing, False)
        d = self.SIZE
        size = d - 2
        box = QRectF(1, (self.height() - size) / 2, size, size)
        if self.isChecked():
            accent = theme.accent_solid(self._accent())
            p.fillRect(box, QColor(accent))
            p.setPen(QPen(QColor(theme.mix(accent, "#ffffff", 0.45)), 2))
            p.drawLine(box.topLeft(), box.topRight())
            p.drawLine(box.topLeft(), box.bottomLeft())
            p.setPen(QPen(QColor(theme.mix(accent, "#000000", 0.35)), 2))
            p.drawLine(box.bottomLeft(), box.bottomRight())
            p.drawLine(box.topRight(), box.bottomRight())
            pen = QPen(QColor(theme.on_accent(self._accent())), 2.4)
            pen.setCapStyle(Qt.SquareCap)
            pen.setJoinStyle(Qt.MiterJoin)
            p.setPen(pen)
            path = QPainterPath()
            path.moveTo(box.left() + box.width() * 0.24, box.top() + box.height() * 0.52)
            path.lineTo(box.left() + box.width() * 0.43, box.top() + box.height() * 0.72)
            path.lineTo(box.left() + box.width() * 0.78, box.top() + box.height() * 0.30)
            p.drawPath(path)
        else:
            p.fillRect(box, QColor(theme.mix(theme.BG, theme.CARD, 0.35)))
            edge = theme.accent(self._accent()) if (self.underMouse() and self.isEnabled()) else theme.SHADOW
            p.setPen(QPen(QColor(edge), 2))
            p.drawLine(box.topLeft(), box.topRight())
            p.drawLine(box.topLeft(), box.bottomLeft())
            p.setPen(QPen(QColor(theme.HILITE), 2))
            p.drawLine(box.bottomLeft(), box.bottomRight())
            p.drawLine(box.topRight(), box.bottomRight())

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        if theme.is_minecraft():
            self._paint_minecraft(p)
            p.end()
            return
        p.setRenderHint(QPainter.Antialiasing, True)
        d = self.SIZE
        inset = 0.75
        size = d - inset * 2
        box = QRectF(inset, (self.height() - size) / 2, size, size)
        radius = box.width() / 2

        if self.isChecked():
            accent = theme.accent_solid(self._accent())
            grad = QLinearGradient(box.topLeft(), box.bottomRight())
            grad.setColorAt(0.0, theme.mix(accent, "#ffffff", 0.16))
            grad.setColorAt(1.0, accent)
            p.setBrush(grad)
            p.setPen(QPen(QColor(accent), 1.4))
            p.drawEllipse(box)
            pen = QPen(QColor(theme.on_accent(self._accent())), 2.2)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            path = QPainterPath()
            path.moveTo(box.left() + box.width() * 0.26, box.top() + box.height() * 0.52)
            path.lineTo(box.left() + box.width() * 0.44, box.top() + box.height() * 0.70)
            path.lineTo(box.left() + box.width() * 0.76, box.top() + box.height() * 0.32)
            p.drawPath(path)
        else:
            p.setBrush(QColor(theme.mix(theme.BG, theme.CARD, 0.35)))
            edge = theme.BORDER_LIGHT
            if self.underMouse() and self.isEnabled():
                edge = theme.mix(theme.BORDER_LIGHT, theme.accent(self._accent()), 0.45)
            if not self.isEnabled():
                edge = theme.BORDER
            p.setPen(QPen(QColor(edge), 1.5))
            p.drawEllipse(box)
        p.end()

    def _accent(self) -> str:
        return getattr(self, "_accent_name", None) or get_config().get("accent", "blue")

    def refresh_accent(self) -> None:
        self._accent_name = get_config().get("accent", "blue")
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()


class ToggleSwitch(QCheckBox):
    WIDTH = 40
    HEIGHT = 22

    def __init__(self, checked: bool = False, parent=None, tip: str = ""):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self._offset = 1.0 if checked else 0.0
        self._accent_name = get_config().get("accent", "blue")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(self.WIDTH, self.HEIGHT)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setStyleSheet(
            "QCheckBox{background:transparent;border:none;padding:0;margin:0;}"
            "QCheckBox::indicator{width:0;height:0;}")
        self.setAccessibleName(tip)
        if tip:
            self.setToolTip(tip)
        self.setAttribute(Qt.WA_Hover, True)
        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def get_offset(self) -> float:
        return self._offset

    def set_offset(self, value: float) -> None:
        self._offset = max(0.0, min(1.0, float(value)))
        self.update()

    offset = Property(float, get_offset, set_offset)

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def sizeHint(self) -> QSize:
        return QSize(self.WIDTH, self.HEIGHT)

    def hitButton(self, pos: QPoint) -> bool:
        return self.rect().contains(pos)

    def _paint_minecraft(self, p: QPainter) -> None:
        p.setRenderHint(QPainter.Antialiasing, False)
        enabled = self.isEnabled()
        accent = theme.accent_solid(self._accent_name)
        track = QRectF(1, 1, self.WIDTH - 2, self.HEIGHT - 2)
        t = self._offset
        off_fill = QColor(theme.mix(theme.BG, theme.CARD, 0.35))
        on_fill = QColor(accent)
        fill = QColor(
            int(off_fill.red() + (on_fill.red() - off_fill.red()) * t),
            int(off_fill.green() + (on_fill.green() - off_fill.green()) * t),
            int(off_fill.blue() + (on_fill.blue() - off_fill.blue()) * t),
        )
        if not enabled:
            fill = QColor(theme.mix(fill.name(), theme.BG, 0.55))
        p.fillRect(track, fill)
        edge_top = QColor(theme.SHADOW)
        edge_bottom = QColor(theme.HILITE)
        if self.underMouse() and enabled:
            edge_top = QColor(theme.accent(self._accent_name))
        p.setPen(QPen(edge_top, 2))
        p.drawLine(track.topLeft(), track.topRight())
        p.drawLine(track.topLeft(), track.bottomLeft())
        p.setPen(QPen(edge_bottom, 2))
        p.drawLine(track.bottomLeft(), track.bottomRight())
        p.drawLine(track.topRight(), track.bottomRight())
        margin = 4.0
        diameter = self.HEIGHT - margin * 2
        travel = self.WIDTH - diameter - margin * 2
        knob = QRectF(margin + travel * t, margin, diameter, diameter)
        knob_color = theme.HILITE if theme.is_light() else theme.TEXT_DIM
        p.fillRect(knob, QColor(knob_color if enabled else theme.TEXT_MUTED))
        p.setPen(QPen(QColor(theme.OUTLINE), 1))
        p.drawRect(knob)

    def paintEvent(self, event):
        p = QPainter(self)
        if theme.is_minecraft():
            self._paint_minecraft(p)
            p.end()
            return
        p.setRenderHint(QPainter.Antialiasing, True)
        enabled = self.isEnabled()
        accent = theme.accent_solid(self._accent_name)
        track = QRectF(0.75, 0.75, self.WIDTH - 1.5, self.HEIGHT - 1.5)
        radius = track.height() / 2
        t = self._offset

        off_fill = QColor(theme.mix(theme.BG, theme.CARD, 0.55))
        on_fill = QColor(accent)
        fill = QColor(
            int(off_fill.red() + (on_fill.red() - off_fill.red()) * t),
            int(off_fill.green() + (on_fill.green() - off_fill.green()) * t),
            int(off_fill.blue() + (on_fill.blue() - off_fill.blue()) * t),
        )
        off_edge = QColor(theme.BORDER_LIGHT)
        on_edge = QColor(accent)
        edge = QColor(
            int(off_edge.red() + (on_edge.red() - off_edge.red()) * t),
            int(off_edge.green() + (on_edge.green() - off_edge.green()) * t),
            int(off_edge.blue() + (on_edge.blue() - off_edge.blue()) * t),
        )
        if not enabled:
            fill = QColor(theme.mix(fill.name(), theme.BG, 0.55))
            edge = QColor(theme.BORDER)
        elif self.underMouse():
            edge = QColor(theme.mix(edge.name(), accent, 0.5))
        p.setBrush(fill)
        p.setPen(QPen(edge, 1.5))
        p.drawRoundedRect(track, radius, radius)

        margin = 3.0
        diameter = self.HEIGHT - margin * 2
        travel = self.WIDTH - diameter - margin * 2
        knob_x = margin + travel * t
        knob = QRectF(knob_x, margin, diameter, diameter)
        if enabled:
            knob_color = QColor(theme.mix(theme.TEXT_DIM, "#ffffff", t))
        else:
            knob_color = QColor(theme.TEXT_MUTED)
        p.setBrush(knob_color)
        p.setPen(QPen(QColor(0, 0, 0, 55), 1))
        p.drawEllipse(knob)

        if self.hasFocus():
            focus = track.adjusted(-1.5, -1.5, 1.5, 1.5)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(theme.accent_soft(self._accent_name, 180)), 1.5))
            p.drawRoundedRect(focus, radius + 1.5, radius + 1.5)
        p.end()

    def refresh_accent(self) -> None:
        self._accent_name = get_config().get("accent", "blue")
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()


class Badge(QLabel):
    def __init__(self, text: str = "", color: str = "", parent=None,
                 compact: bool = False):
        super().__init__(text, parent)
        self._compact = compact
        self.set_color(color or theme.INFO)
        self.setAlignment(Qt.AlignCenter)
        self.setFont(theme.ui_font(11, 700))
        self.setContentsMargins(0, 0, 0, 0)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)

    def set_color(self, color: str) -> None:
        self._color = color
        c = QColor(color)
        bg = f"rgba({c.red()}, {c.green()}, {c.blue()}, 0.18)"
        border = f"rgba({c.red()}, {c.green()}, {c.blue()}, 0.36)"
        fg = theme.badge_fg(color)
        padding = "0px 4px" if self._compact else "2px 7px"
        if theme.is_minecraft():
            radius = 0
        else:
            radius = 7 if self._compact else theme.RADIUS_BADGE
        border_w = 2 if theme.is_minecraft() else 1
        self.setStyleSheet(
            f"background:{bg};color:{fg};border:{border_w}px solid {border};"
            f"border-radius:{radius}px;padding:{padding};"
            "font-weight:700;font-size:11px;")


def developer_badge(author: str, parent=None) -> Optional[QLabel]:
    from ..plugins import is_official_developer

    if not is_official_developer(author):
        return None
    badge = QLabel(parent)
    badge.setPixmap(icons.make_pixmap("verified", theme.VERIFIED_BLUE, 14))
    badge.setFixedSize(14, 14)
    badge.setAlignment(Qt.AlignCenter)
    tip = get_config().t("plugins_official_developer")
    badge.setToolTip(tip)
    badge.setAccessibleName(tip)
    return badge


class SearchBox(QLineEdit):
    def __init__(self, placeholder: str = "", parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setClearButtonEnabled(True)
        self.setMinimumHeight(38)
        self._search_action = self.addAction(
            icons.make_icon("search", theme.TEXT_MUTED, 16),
            QLineEdit.LeadingPosition)
        self._search_action.setToolTip("")

    def _paint_search_icon(self) -> None:
        color = (theme.accent(get_config().get("accent", "blue"))
                 if self.hasFocus() else theme.TEXT_MUTED)
        self._search_action.setIcon(icons.make_icon("search", color, 16))

    def refresh_accent(self) -> None:
        self._paint_search_icon()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._paint_search_icon()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self._paint_search_icon()


class Toast(QFrame):
    SHADOW_PAD = 8
    CARD_HEIGHT = 48
    RADIUS = 12

    def __init__(self, parent, text: str = "", kind: str = "info", msec: int = 3200):
        super().__init__(parent)
        accent = theme.accent(get_config().get("accent", "blue"))
        colors = {
            "info": accent, "success": theme.SUCCESS,
            "warning": theme.WARNING, "error": theme.DANGER,
        }
        color = colors.get(kind, theme.INFO)
        self._color = QColor(color)
        icon_name = {"info": "info", "success": "check", "warning": "alert",
                     "error": "close"}.get(kind, "info")
        self.setFixedHeight(self.CARD_HEIGHT + self.SHADOW_PAD * 2)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(self.SHADOW_PAD + 13, self.SHADOW_PAD,
                               self.SHADOW_PAD + 16, self.SHADOW_PAD)
        lay.setSpacing(11)

        ico = QLabel()
        ico.setFixedSize(30, 30)
        ico.setAlignment(Qt.AlignCenter)
        ico_color = theme.toast_icon_fg(color)
        ico.setPixmap(icons.make_pixmap(icon_name, ico_color, 18))
        c = self._color
        ico_radius = 0 if theme.is_minecraft() else 9
        ico.setStyleSheet(
            f"background:rgba({c.red()}, {c.green()}, {c.blue()}, 0.18);"
            f"border:1px solid rgba({c.red()}, {c.green()}, {c.blue()}, 0.34);"
            f"border-radius:{ico_radius}px;")
        lay.addWidget(ico, 0, Qt.AlignVCenter)

        txt = QLabel(text)
        txt.setFont(theme.ui_font(12, 600))
        txt.setStyleSheet(f"color:{theme.TEXT};background:transparent;border:none;")
        lay.addWidget(txt, 0, Qt.AlignVCenter)
        lay.addStretch(1)

        self._effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._effect)
        self._effect.setOpacity(0.0)
        self._anim = QPropertyAnimation(self._effect, b"opacity", self)
        self._anim.setDuration(220)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.show()
        self._anim.start()
        QTimer.singleShot(msec, self._fade_out)

    def paintEvent(self, event):
        p = QPainter(self)
        pad = self.SHADOW_PAD
        card = QRectF(pad + 0.5, pad + 0.5,
                      self.width() - pad * 2 - 1, self.height() - pad * 2 - 1)
        if theme.is_minecraft():
            p.setRenderHint(QPainter.Antialiasing, False)
            p.fillRect(card, QColor(theme.CARD))
            p.setPen(QPen(QColor(theme.SHADOW), 2))
            p.drawLine(card.topRight(), card.bottomRight())
            p.drawLine(card.bottomLeft(), card.bottomRight())
            p.setPen(QPen(QColor(theme.HILITE), 2))
            p.drawLine(card.topLeft(), card.topRight())
            p.drawLine(card.topLeft(), card.bottomLeft())
            p.end()
            return
        p.setRenderHint(QPainter.Antialiasing, True)
        radius = self.RADIUS

        p.setPen(Qt.NoPen)
        for spread, offset, alpha in ((4.0, 2.0, 14), (2.5, 2.0, 22), (1.0, 2.0, 30)):
            shadow = card.adjusted(-spread, -spread + offset, spread, spread + offset)
            p.setBrush(QColor(0, 0, 0, alpha))
            p.drawRoundedRect(shadow, radius + spread, radius + spread)

        grad = QLinearGradient(card.topLeft(), card.bottomLeft())
        grad.setColorAt(0.0, QColor(theme.mix(theme.CARD, "#ffffff", 0.045)))
        grad.setColorAt(1.0, QColor(theme.mix(theme.CARD, theme.BG, 0.18)))
        p.setBrush(grad)
        edge = QColor(theme.mix(theme.BORDER_LIGHT, self._color.name(), 0.42))
        p.setPen(QPen(edge, 1.0))
        p.drawRoundedRect(card, radius, radius)
        p.end()

    def _fade_out(self) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._effect.opacity())
        self._anim.setEndValue(0.0)
        self._anim.setDuration(260)
        self._anim.finished.connect(self.deleteLater)
        self._anim.start()


def toast(parent, text: str, kind: str = "info", msec: int = 3200) -> Toast:
    win = parent.window() if hasattr(parent, "window") else parent
    t = Toast(win, text, kind, msec)
    t.adjustSize()
    max_w = max(220, win.width() - 60)
    t.setFixedWidth(min(max(t.sizeHint().width() + 8, 260), max_w))
    gap = 24 - Toast.SHADOW_PAD
    t.move(max(12, win.width() - t.width() - gap),
           max(12, win.height() - t.height() - gap))
    t.raise_()
    return t


class SearchField(SearchBox):
    pass


class ScrollArea(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.NoFrame)
        self._inner = QWidget()
        self._inner.setObjectName("ScrollInner")
        lay = QVBoxLayout(self._inner)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(12)
        self.setWidget(self._inner)
        self.body = lay

    def add(self, w: QWidget) -> QWidget:
        self.body.addWidget(w)
        return w

    def add_layout(self, lay) -> None:
        self.body.addLayout(lay)


class InstanceIcon(QWidget):
    def __init__(self, color: str = "#5aa469", size: int = 52, glyph: str = "cube",
                 parent=None):
        super().__init__(parent)
        self._color = color
        self._glyph = glyph
        self.setFixedSize(size, size)

    def paintEvent(self, e):
        p = QPainter(self)
        s = min(self.width(), self.height())
        rect = QRect(0, 0, s, s)
        if theme.is_minecraft():
            p.setRenderHint(QPainter.Antialiasing, False)
            p.fillRect(rect, QColor(self._color))
            p.setPen(QPen(QColor(theme.mix(self._color, "#ffffff", 0.42)), 3))
            p.drawLine(1, 2, s - 1, 2)
            p.drawLine(2, 1, 2, s - 1)
            p.setPen(QPen(QColor(theme.mix(self._color, "#000000", 0.42)), 3))
            p.drawLine(0, s - 2, s, s - 2)
            p.drawLine(s - 2, 0, s - 2, s)
        else:
            p.setRenderHint(QPainter.Antialiasing, True)
            c = QColor(self._color)
            grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
            grad.setColorAt(0, c.lighter(135).name())
            grad.setColorAt(1, c.darker(125).name())
            path = QPainterPath()
            path.addRoundedRect(0, 0, s, s, s * 0.26, s * 0.26)
            p.fillPath(path, grad)
            p.setPen(QColor(255, 255, 255, 40))
            p.drawPath(path)

        inner = s * 0.52
        pm = icons.make_pixmap(self._glyph, "#ffffff", int(inner), ratio=8.0)
        p.drawPixmap(int((s - inner) / 2), int((s - inner) / 2), pm)


def round_pixmap(path: Path, size: int = 40) -> QPixmap:
    pm = QPixmap(str(path))
    if pm.isNull():
        return QPixmap()
    pm = pm.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    out = QPixmap(size, size)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing, True)
    path_obj = QPainterPath()
    path_obj.addEllipse(0, 0, size, size)
    p.setClipPath(path_obj)
    p.drawPixmap(-(pm.width() - size) // 2, -(pm.height() - size) // 2, pm)
    p.end()
    return out


class _ImageLoader(QObject):
    loaded = Signal(object)

    def __init__(self, lab: QLabel, size: int) -> None:
        super().__init__(lab)
        self._lab = lab
        self._size = size

    def fetch(self, url: str) -> None:
        data = None
        try:
            import requests

            r = requests.get(url, timeout=10,
                             headers={"User-Agent": "FimpleLauncher/1.0"})
            if r.status_code == 200 and r.content:
                data = r.content
                _IMAGE_DATA_CACHE[url] = data
        except Exception:
            pass
        try:
            self.loaded.emit(data)
        except RuntimeError:
            pass

    def apply(self, data) -> None:
        if not data:
            return
        try:
            size = self._size
            pm = QPixmap()
            if not pm.loadFromData(data):
                return
            pm = pm.scaled(size, size, Qt.KeepAspectRatioByExpanding,
                           Qt.SmoothTransformation)
            mask = QPixmap(size, size)
            mask.fill(Qt.transparent)
            p = QPainter(mask)
            p.setRenderHint(QPainter.Antialiasing, True)
            path = QPainterPath()
            path.addRoundedRect(0, 0, size, size, size * 0.22, size * 0.22)
            p.setClipPath(path)
            p.drawPixmap(0, 0, pm)
            p.end()
            self._lab.setPixmap(mask)
        except RuntimeError:
            pass


def network_image(url: str, size: int = 32, parent: Optional[QWidget] = None,
                  fallback: Optional[QPixmap] = None) -> QLabel:
    lab = QLabel(parent)
    lab.setFixedSize(size, size)
    lab.setAlignment(Qt.AlignCenter)
    lab.setStyleSheet("border-radius:8px;background:transparent;")
    if fallback is not None and not fallback.isNull():
        lab.setPixmap(fallback)

    loader = _ImageLoader(lab, size)
    loader.loaded.connect(loader.apply, Qt.QueuedConnection)

    cached = _IMAGE_DATA_CACHE.get(url)
    if cached:
        loader.apply(cached)
        return lab

    import threading

    threading.Thread(target=loader.fetch, args=(url,), daemon=True).start()
    return lab


class ProgressRow(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._cancelling = False
        self._cancellable = True
        self.setObjectName("CardFlat")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 11, 14, 13)
        lay.setSpacing(9)
        top = QHBoxLayout()
        self.status = label("", size=12, bold=True)
        self.pct = label("", size=11, color=theme.TEXT_MUTED)
        top.addWidget(self.status, 1)
        top.addWidget(self.pct)
        lay.addLayout(top)
        cancel_text = get_config().t("cancel")
        self.cancel_btn = IconButton("close", theme.TEXT_DIM, 28,
                                     tip=cancel_text)
        self.cancel_btn.setAccessibleName(cancel_text)
        self.cancel_btn.clicked.connect(self._cancel)
        top.addWidget(self.cancel_btn)
        lay.addWidget(self.progressbar())

    def progressbar(self) -> QWidget:
        from PySide6.QtWidgets import QProgressBar

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        return self.bar

    def reset(self) -> None:
        self._cancelling = False
        self._cancellable = True
        self.cancel_btn.setVisible(True)
        self.cancel_btn.setEnabled(True)

    def set_cancellable(self, allowed: bool) -> None:
        self._cancellable = bool(allowed)
        self.cancel_btn.setEnabled(self._cancellable and not self._cancelling)

    def set(self, text: str, percent: int = -1) -> None:
        if self._cancelling:
            return
        self.cancel_btn.setVisible(True)
        self.cancel_btn.setEnabled(self._cancellable)
        self.status.setText(text)
        if percent >= 0:
            value = max(0, min(100, int(percent)))
            self.bar.setRange(0, 100)
            self.bar.setValue(value)
            self.pct.setText(f"{value}%")
        else:
            from PySide6.QtWidgets import QProgressBar

            self.bar.setRange(0, 0)
            self.pct.setText("")

    def set_status(self, text: str) -> None:
        if self._cancelling:
            return
        self.status.setText(text)

    def set_cancelling(self, text: str = "") -> None:
        self._cancelling = True
        self.bar.setRange(0, 0)
        self.pct.setText("")
        self.status.setText(text or get_config().t("fimple_cancelling"))
        self.cancel_btn.setEnabled(False)

    def set_done(self, text: str) -> None:
        from PySide6.QtWidgets import QProgressBar

        self._cancelling = False
        self._cancellable = False
        self.bar.setRange(0, 100)
        self.bar.setValue(100)
        self.status.setText(text)
        self.pct.setText("100%")
        self.cancel_btn.setVisible(False)

    def _cancel_handler(self):
        w = self.parentWidget()
        while w is not None:
            fn = getattr(w, "cancel_current", None)
            if callable(fn):
                return fn
            w = w.parentWidget()
        return None

    def _cancel(self) -> None:
        if self._cancelling or not self._cancellable:
            return
        handler = self._cancel_handler()
        if handler is None:
            return
        try:
            handler()
        except RuntimeError:
            pass
