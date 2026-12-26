from __future__ import annotations

import re

from .. import paths, utils

from PySide6.QtCore import QLibraryInfo, QTranslator
from PySide6.QtGui import QColor, QFont, QFontDatabase

from ..config import ACCENTS

THEME_FIMPLE = "fimple"
THEME_MINECRAFT = "minecraft"
THEME_MINECRAFT_DARK = "minecraft_dark"
THEMES = (THEME_FIMPLE, THEME_MINECRAFT, THEME_MINECRAFT_DARK)

_THEME = THEME_FIMPLE

_PALETTES: dict[str, dict] = {
    THEME_FIMPLE: {
        "LIGHT": False,
        "BG": "#15181c",
        "BG_ALT": "#1b1f24",
        "CARD": "#23282e",
        "CARD_HOVER": "#2c323a",
        "CARD_ACTIVE": "#343b45",
        "BORDER": "#333940",
        "BORDER_LIGHT": "#414953",
        "HILITE": "#ffffff",
        "SHADOW": "#000000",
        "OUTLINE": "#0c0e11",
        "TEXT": "#f0f3f6",
        "TEXT_DIM": "#a7b0bb",
        "TEXT_MUTED": "#7b858f",
        "SUCCESS": "#22c55e",
        "WARNING": "#f59e0b",
        "DANGER": "#ef4444",
        "INFO": "#38bdf8",
        "VERIFIED_BLUE": "#3b82f6",
        "GRASS": "#7cb342",
        "CONSOLE_BG": "#15181c",
        "CONSOLE_FG": "#a7b0bb",
        "RADIUS_CARD": 16,
        "RADIUS_PANEL": 14,
        "RADIUS_CONTROL": 12,
        "RADIUS_BADGE": 9,
        "RADIUS_CHIP": 11,
        "GAP_TIGHT": 6,
        "GAP": 10,
        "GAP_WIDE": 14,
        "PAD_PAGE": 18,
        "PAD_CARD": 13,
    },
    THEME_MINECRAFT: {
        "LIGHT": True,
        "BG": "#c6c6c6",
        "BG_ALT": "#b0b0b0",
        "CARD": "#d2d2d2",
        "CARD_HOVER": "#e0e0e0",
        "CARD_ACTIVE": "#bcbcbc",
        "BORDER": "#4a4a4a",
        "BORDER_LIGHT": "#f6f6f6",
        "HILITE": "#ffffff",
        "SHADOW": "#5a5a5a",
        "OUTLINE": "#2b2b2b",
        "TEXT": "#252525",
        "TEXT_DIM": "#424242",
        "TEXT_MUTED": "#606060",
        "SUCCESS": "#1b8a3a",
        "WARNING": "#b26a00",
        "DANGER": "#c62828",
        "INFO": "#1565c0",
        "VERIFIED_BLUE": "#2563eb",
        "GRASS": "#5d9c3a",
        "CONSOLE_BG": "#1f1f1f",
        "CONSOLE_FG": "#e6e6e6",
        "RADIUS_CARD": 0,
        "RADIUS_PANEL": 0,
        "RADIUS_CONTROL": 0,
        "RADIUS_BADGE": 0,
        "RADIUS_CHIP": 0,
        "GAP_TIGHT": 6,
        "GAP": 10,
        "GAP_WIDE": 14,
        "PAD_PAGE": 18,
        "PAD_CARD": 13,
    },
    THEME_MINECRAFT_DARK: {
        "LIGHT": False,
        "BG": "#1f2124",
        "BG_ALT": "#17191c",
        "CARD": "#2b2e33",
        "CARD_HOVER": "#353940",
        "CARD_ACTIVE": "#24272b",
        "BORDER": "#454a52",
        "BORDER_LIGHT": "#5a616b",
        "HILITE": "#5f6875",
        "SHADOW": "#121417",
        "OUTLINE": "#08090a",
        "TEXT": "#eef1f4",
        "TEXT_DIM": "#b3bcc6",
        "TEXT_MUTED": "#7e8894",
        "SUCCESS": "#4ade80",
        "WARNING": "#fbbf24",
        "DANGER": "#ef4444",
        "INFO": "#60a5fa",
        "VERIFIED_BLUE": "#60a5fa",
        "GRASS": "#6fbf4a",
        "CONSOLE_BG": "#141619",
        "CONSOLE_FG": "#cfd6de",
        "RADIUS_CARD": 0,
        "RADIUS_PANEL": 0,
        "RADIUS_CONTROL": 0,
        "RADIUS_BADGE": 0,
        "RADIUS_CHIP": 0,
        "GAP_TIGHT": 6,
        "GAP": 10,
        "GAP_WIDE": 14,
        "PAD_PAGE": 18,
        "PAD_CARD": 13,
    },
}


def _apply_palette(palette: dict) -> None:
    globals().update(palette)


_apply_palette(_PALETTES[_THEME])


def current_theme() -> str:
    return _THEME


def set_theme(name: str) -> str:
    global _THEME
    if name not in _PALETTES:
        name = THEME_FIMPLE
    _THEME = name
    _apply_palette(_PALETTES[name])
    return name


def is_minecraft() -> bool:
    return _THEME in (THEME_MINECRAFT, THEME_MINECRAFT_DARK)


def is_light() -> bool:
    return bool(globals().get("LIGHT", False))


_HEX_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def normalize_hex(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    match = _HEX_COLOR_RE.match(value.strip())
    if not match:
        return None
    raw = match.group(1)
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    return f"#{raw.lower()}"


def accent(name: str = "blue") -> str:
    if isinstance(name, str):
        if name in ACCENTS:
            return ACCENTS[name]
        custom = normalize_hex(name)
        if custom:
            return custom
    return ACCENTS["blue"]

def accent_soft(name: str = "blue", alpha: int = 38) -> str:
    c = QColor(accent(name))
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha / 255:.3f})"

def mix(c1: str, c2: str, t: float = 0.5) -> str:
    a, b = QColor(c1), QColor(c2)
    return QColor(
        int(a.red() + (b.red() - a.red()) * t),
        int(a.green() + (b.green() - a.green()) * t),
        int(a.blue() + (b.blue() - a.blue()) * t),
    ).name()

def _luminance(color: str) -> float:
    c = QColor(color)
    def channel(value: int) -> float:
        v = value / 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * channel(c.red()) + 0.7152 * channel(c.green()) + 0.0722 * channel(c.blue())

def on_accent(name: str = "blue") -> str:
    ink = "#1f1f1f" if is_light() else "#15181c"
    return ink if _luminance(accent(name)) >= 0.30 else "#ffffff"

def accent_solid(name: str = "blue") -> str:
    a = accent(name)
    return mix(a, "#000000", 0.12) if on_accent(name) == "#ffffff" else a

def accent_ink(name: str = "blue") -> str:
    if is_light():
        return mix(accent(name), "#000000", 0.35)
    return mix(accent(name), "#ffffff", 0.40)


def badge_fg(color: str) -> str:
    if is_light():
        return mix(color, "#000000", 0.28)
    return mix(color, "#ffffff", 0.34)


def toast_icon_fg(color: str) -> str:
    if is_light():
        return mix(color, "#000000", 0.10)
    return mix(color, "#ffffff", 0.28)


def panel_edge() -> str:
    return BORDER if is_light() else BORDER_LIGHT


_QT_TRANSLATORS: list[QTranslator] = []


def install_qt_translator(lang: str) -> None:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        return
    for translator in _QT_TRANSLATORS:
        app.removeTranslator(translator)
    _QT_TRANSLATORS.clear()
    if not lang or lang == "en":
        return
    path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    translator = QTranslator()
    if translator.load(f"qtbase_{lang}", path):
        app.installTranslator(translator)
        _QT_TRANSLATORS.append(translator)


_FONT_FAMILIES: dict[str, str] = {}

_MONOCRAFT_FILES = ("Monocraft-Regular.ttf", "Monocraft-Bold.ttf")


def _load_font(key: str, filenames: tuple[str, ...]) -> str:
    if key in _FONT_FAMILIES:
        return _FONT_FAMILIES[key]
    family = ""
    for folder in (paths.resource_dir(), paths.base_dir()):
        loaded = False
        for name in filenames:
            font_path = folder / "assets" / "fonts" / name
            if not font_path.is_file():
                continue
            font_id = QFontDatabase.addApplicationFont(str(font_path))
            if font_id == -1:
                continue
            families = QFontDatabase.applicationFontFamilies(font_id)
            if families:
                family = families[0]
                loaded = True
        if loaded:
            break
    _FONT_FAMILIES[key] = family
    return family


def pixel_font_family() -> str:
    return _load_font("monocraft", _MONOCRAFT_FILES)


def ui_font(size: int = 13, weight: int = 400) -> QFont:
    if is_minecraft():
        family = pixel_font_family()
        if family:
            f = QFont(family, size)
            f.setWeight(QFont.Weight(weight))
            f.setHintingPreference(QFont.PreferFullHinting)
            return f
    for family in ("Segoe UI Variable Text", "Segoe UI", "Inter", "SF Pro Text",
                   "Noto Sans", "DejaVu Sans", "Arial"):
        if family in QFontDatabase.families():
            f = QFont(family, size)
            f.setWeight(QFont.Weight(weight))
            f.setHintingPreference(QFont.PreferFullHinting)
            return f
    return QFont("", size)


def display_font_family() -> str:
    if is_minecraft():
        family = pixel_font_family()
        if family:
            return family
    return _load_font("unbounded", ("Unbounded-Bold.ttf",))


def mono_font(size: int = 12) -> QFont:
    if is_minecraft():
        family = pixel_font_family()
        if family:
            return QFont(family, size)
    for family in ("Cascadia Code", "JetBrains Mono", "Consolas", "DejaVu Sans Mono",
                   "Menlo", "Courier New"):
        if family in QFontDatabase.families():
            return QFont(family, size)
    return QFont("monospace", size)

_BASE_APP_FONT = None


def apply_app_font(app) -> None:
    global _BASE_APP_FONT
    if app is None:
        return
    if _BASE_APP_FONT is None:
        _BASE_APP_FONT = app.font()
    app.setFont(ui_font(13) if is_minecraft() else _BASE_APP_FONT)


def emoji_font(size: int = 16) -> QFont:
    for family in ("Segoe UI Emoji", "Noto Color Emoji", "Apple Color Emoji",
                   "Twemoji Mozilla", "Symbola"):
        if family in QFontDatabase.families():
            return QFont(family, size)
    return QFont("", size)

def _fimple_stylesheet(accent_name: str = "blue") -> str:
    a = accent(accent_name)
    a_hover = mix(a, "#ffffff", 0.15)
    ink = accent_ink(accent_name)
    on_a = on_accent(accent_name)
    solid = accent_solid(accent_name)
    if on_a == "#ffffff":
        solid_hover = mix(solid, "#ffffff", 0.10)
        solid_dark = mix(solid, "#000000", 0.18)
        play_top = mix(solid, "#ffffff", 0.10)
    else:
        solid_hover = mix(solid, "#ffffff", 0.14)
        solid_dark = mix(solid, "#000000", 0.12)
        play_top = mix(solid, "#ffffff", 0.16)
    soft = accent_soft(accent_name, 46)

    css = f"""
* {{
    outline: 0;
}}

QWidget {{
    background: transparent;
    color: {TEXT};
    font-size: 13px;
}}

QToolTip {{
    background: {CARD};
    color: {TEXT};
    border: 1px solid {mix(BORDER_LIGHT, a, 0.55)};
    border-radius: 10px;
    padding: 6px 9px;
}}

#Root {{
    background: {BG};
}}

#Sidebar {{
    background: {BG_ALT};
    border-right: 1px solid {BORDER};
}}

#SidebarTitle {{
    font-size: 18px;
    font-weight: 700;
    color: {TEXT};
    padding: 4px 0;
}}

#SidebarBadge {{
    color: {a};
    font-size: 18px;
    font-weight: 800;
}}

#PageTitle {{
    font-size: 23px;
    font-weight: 700;
}}

#PageSubtitle {{
    color: {TEXT_DIM};
    font-size: 13px;
}}

#Card {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_CARD}px;
}}

#Card:hover {{
    background: {CARD_HOVER};
    border: 1px solid {BORDER_LIGHT};
}}

#CardFlat {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_PANEL}px;
}}

#CardSelected {{
    background: {CARD_ACTIVE};
    border: 1px solid {a};
    border-radius: {RADIUS_CARD}px;
}}

#Divider {{
    background: {BORDER};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}

#SectionTitle {{
    font-size: 13px;
    font-weight: 700;
    color: {TEXT_DIM};
}}

#Hint {{
    color: {TEXT_MUTED};
    font-size: 12px;
}}

#Dim {{
    color: {TEXT_DIM};
}}

#Mono {{
    font-family: "Cascadia Code", "JetBrains Mono", "Consolas", monospace;
    font-size: 12px;
    color: {TEXT_DIM};
}}
QPushButton {{
    background: {CARD};
    color: {TEXT};
    border: 1px solid {BORDER_LIGHT};
    border-radius: {RADIUS_CONTROL}px;
    padding: 7px 14px;
    font-weight: 600;
}}
QPushButton:hover {{
    background: {CARD_HOVER};
    border-color: {mix(BORDER_LIGHT, a, 0.5)};
}}
QPushButton:pressed {{
    background: {CARD_ACTIVE};
}}
QPushButton:disabled {{
    color: {TEXT_MUTED};
    background: {mix(CARD, BG, 0.5)};
    border-color: {BORDER};
}}

QPushButton#Primary {{
    background: {solid};
    color: {on_a};
    border: 1px solid {solid};
    border-radius: {RADIUS_CONTROL}px;
    padding: 7px 14px;
    font-weight: 700;
}}
QPushButton#Primary:hover {{ background: {solid_hover}; border-color: {solid_hover}; }}
QPushButton#Primary:pressed {{ background: {solid_dark}; border-color: {solid_dark}; }}
QPushButton#Primary:disabled {{
    background: {mix(solid, BG, 0.65)};
    border-color: transparent;
    color: {mix(on_a, BG, 0.42)};
}}

QPushButton#Danger {{
    background: {DANGER};
    color: #ffffff;
    border: 1px solid {DANGER};
    font-weight: 700;
}}
QPushButton#Danger:hover {{ background: {mix(DANGER, "#ffffff", 0.15)}; }}

QPushButton#Ghost {{
    background: transparent;
    border: 1px solid transparent;
    color: {TEXT_DIM};
    padding: 6px 10px;
}}
QPushButton#Ghost:hover {{
    background: {soft};
    color: {ink};
    border-color: {mix(a, BG, 0.35)};
}}

QPushButton#Play {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 {play_top}, stop:1 {solid});
    color: {on_a};
    border: none;
    border-radius: {RADIUS_CONTROL}px;
    font-size: 18px;
    font-weight: 800;
    padding: 13px 10px;
}}
QPushButton#Play:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 {mix(solid, "#ffffff", 0.20)}, stop:1 {solid_hover});
}}
QPushButton#Play:pressed {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 {solid}, stop:1 {solid_dark});
}}
QPushButton#Play:disabled {{
    background: {CARD};
    color: {TEXT_MUTED};
    border: none;
}}

QPushButton#Accent {{
    background: {soft};
    color: {ink};
    border: 1px solid {mix(a, BG, 0.45)};
    font-weight: 700;
}}
QPushButton#Accent:hover {{
    background: {accent_soft(accent_name, 70)};
    color: {ink};
    border-color: {a};
}}

QPushButton#Chip {{
    background: transparent;
    color: {TEXT_DIM};
    border: 1px solid {BORDER_LIGHT};
    border-radius: {RADIUS_CHIP}px;
    padding: 4px 11px;
    font-weight: 600;
    font-size: 12px;
}}
QPushButton#Chip:hover {{
    color: {TEXT};
    border-color: {mix(BORDER_LIGHT, a, 0.55)};
}}
QPushButton#Chip:checked {{
    background: {soft};
    color: {ink};
    border-color: {a};
}}
QPushButton#Chip:checked:hover {{
    background: {accent_soft(accent_name, 70)};
    color: {ink};
    border-color: {a};
}}
QPushButton#Chip:disabled {{
    color: {TEXT_MUTED};
    border: 1px solid {BORDER};
    background: transparent;
}}
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox {{
    background: {mix(BG, CARD, 0.35)};
    border: 1px solid {BORDER_LIGHT};
    border-radius: 10px;
    padding: 9px 12px;
    selection-background-color: {solid};
    selection-color: {on_a};
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus {{
    border-color: {a};
    background: {mix(BG, CARD, 0.55)};
}}
QLineEdit#AccentHex {{
    font-family: "Cascadia Code", "JetBrains Mono", "Consolas", monospace;
    padding: 6px 10px;
}}
QLineEdit#AccentHex[invalid="true"],
QLineEdit#AccentHex[invalid="true"]:focus {{
    border-color: {DANGER};
}}
QLineEdit::placeholder {{ color: {TEXT_MUTED}; }}

QComboBox {{
    background: {mix(BG, CARD, 0.35)};
    border: 1px solid {BORDER_LIGHT};
    border-radius: 16px;
    padding: 8px 12px;
    min-height: 20px;
}}
QComboBox:hover {{ border-color: {mix(BORDER_LIGHT, a, 0.4)}; }}
QComboBox:focus, QComboBox:on {{ border-color: {a}; }}
QComboBox::drop-down {{
    border: none;
    width: 26px;
    subcontrol-origin: padding;
    subcontrol-position: center right;
}}
QComboBox::down-arrow {{
    image: none;
    width: 0px;
    height: 0px;
}}
QComboBox QAbstractItemView {{
    background: {CARD};
    border: 1px solid {BORDER_LIGHT};
    border-radius: 16px;
    selection-background-color: {soft};
    selection-color: {TEXT};
    padding: 4px;
    outline: 0;
}}
QProgressBar {{
    background: {mix(BG, CARD, 0.3)};
    border: none;
    border-radius: 16px;
    height: 10px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                stop:0 {mix(a, "#ffffff", 0.2)}, stop:1 {a});
    border-radius: 16px;
}}
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{
    background: transparent;
    width: 11px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {BORDER_LIGHT};
    border-radius: 9px;
    min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{ background: {a}; }}
QScrollBar:horizontal {{
    background: transparent;
    height: 11px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: {BORDER_LIGHT};
    border-radius: 9px;
    min-width: 30px;
}}
QScrollBar::handle:horizontal:hover {{ background: {a}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

QSplitter::handle {{
    background: transparent;
}}
QSplitter::handle:vertical {{
    height: 8px;
}}
QCheckBox, QRadioButton {{ spacing: 10px; color: {TEXT}; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 19px; height: 19px;
    border: 1px solid {BORDER_LIGHT};
    background: {mix(BG, CARD, 0.3)};
}}
QCheckBox::indicator {{ border-radius: 10px; }}
QRadioButton::indicator {{ border-radius: 14px; }}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {a}; }}
QCheckBox::indicator:checked {{
    background: {a};
    border-color: {a};
    image: none;
}}
QCheckBox::indicator:checked:hover {{ background: {a_hover}; border-color: {a_hover}; }}
QCheckBox::indicator:unchecked:hover {{ background: {mix(BG, CARD, 0.55)}; }}
QRadioButton::indicator:checked {{
    background: {a};
    border: 5px solid {mix(BG, CARD, 0.3)};
}}
QSlider::groove:horizontal {{
    height: 6px;
    background: {mix(BG, CARD, 0.3)};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{
    background: {a};
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background: #ffffff;
    width: 14px; height: 14px;
    margin: -6px 0;
    border-radius: 9px;
    border: 2px solid {a};
}}
QSlider::handle:horizontal:hover {{ background: {a_hover}; }}
QListWidget, QTreeWidget, QTableWidget {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: {RADIUS_PANEL}px;
    outline: 0;
    padding: 3px;
}}
QListWidget::item {{
    border-radius: {RADIUS_CONTROL}px;
    padding: 3px;
    margin: 1px 0;
}}
QListWidget::item:hover {{ background: {CARD_HOVER}; }}
QListWidget::item:selected, QTreeWidget::item:selected, QTableWidget::item:selected {{
    background: {soft};
    color: {TEXT};
}}
QListWidget::item:selected:hover, QTreeWidget::item:selected:hover,
QTableWidget::item:selected:hover {{
    background: {accent_soft(accent_name, 70)};
}}

QMenu {{
    background: {CARD};
    border: 1px solid {BORDER_LIGHT};
    border-radius: {RADIUS_PANEL}px;
    padding: 5px;
}}
QMenu::item {{
    padding: 6px 22px 6px 12px;
    border-radius: {RADIUS_CONTROL}px;
}}
QMenu::item:selected {{ background: {soft}; color: {ink}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 5px 8px; }}

QDialog {{ background: {BG}; }}
QMessageBox {{ background: {BG}; }}
QMessageBox QLabel {{ color: {TEXT}; font-size: 13px; }}

QTabWidget::pane {{
    border: 1px solid {BORDER};
    border-radius: {RADIUS_PANEL}px;
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {TEXT_DIM};
    padding: 9px 18px;
    margin-right: 4px;
    border-radius: 13px;
    font-weight: 600;
}}
QTabBar::tab:hover {{ background: {CARD_HOVER}; color: {TEXT}; }}
QTabBar::tab:selected, QTabBar::tab:selected:hover {{
    background: {soft};
    color: {ink};
}}
"""
    return _sanitize_css(css)

def _minecraft_stylesheet(accent_name: str = "blue") -> str:
    a = accent(accent_name)
    a_hover = mix(a, HILITE, 0.15)
    ink = accent_ink(accent_name)
    on_a = on_accent(accent_name)
    solid = accent_solid(accent_name)
    solid_light = mix(solid, "#ffffff", 0.45)
    solid_dark = mix(solid, "#000000", 0.35)
    solid_hover = mix(solid, "#ffffff", 0.12)
    solid_press = mix(solid, "#000000", 0.14)
    soft = accent_soft(accent_name, 62)
    soft_hover = accent_soft(accent_name, 92)
    input_bg = mix(BG, CARD, 0.35)
    input_focus_bg = mix(BG, CARD, 0.55)
    disabled_bg = mix(CARD, BG, 0.35)
    btn_hover = mix(CARD_HOVER, a, 0.10)

    css = f"""
* {{
    outline: 0;
}}

QWidget {{
    background: transparent;
    color: {TEXT};
    font-size: 13px;
}}

QToolTip {{
    background: {CARD};
    color: {TEXT};
    border: 2px solid {OUTLINE};
    border-radius: 0;
    padding: 6px 9px;
}}

#Root {{
    background: {BG};
}}

#Sidebar {{
    background: {BG_ALT};
    border-right: 2px solid {BORDER};
}}

#SidebarTitle {{
    font-size: 18px;
    font-weight: 700;
    color: {TEXT};
    padding: 4px 0;
}}

#SidebarBadge {{
    color: {a};
    font-size: 18px;
    font-weight: 800;
}}

#PageTitle {{
    font-size: 23px;
    font-weight: 700;
}}

#PageSubtitle {{
    color: {TEXT_DIM};
    font-size: 13px;
}}

#Card, #CardFlat, #CardSelected {{
    background: {CARD};
    border: 2px solid {SHADOW};
    border-top-color: {HILITE};
    border-left-color: {HILITE};
    border-radius: 0;
}}

#Card:hover {{
    background: {CARD_HOVER};
    border-top-color: {HILITE};
    border-left-color: {HILITE};
}}

#CardSelected {{
    background: {CARD_ACTIVE};
    border: 2px solid {a};
}}

#Divider {{
    background: {BORDER};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}

#SectionTitle {{
    font-size: 13px;
    font-weight: 700;
    color: {TEXT_DIM};
}}

#Hint {{
    color: {TEXT_MUTED};
    font-size: 12px;
}}

#Dim {{
    color: {TEXT_DIM};
}}

#Mono {{
    font-family: "Monocraft", "Cascadia Code", "JetBrains Mono", "Consolas", monospace;
    font-size: 12px;
    color: {TEXT_DIM};
}}

QPushButton {{
    background: {CARD};
    color: {TEXT};
    border: 2px solid {SHADOW};
    border-top-color: {HILITE};
    border-left-color: {HILITE};
    border-radius: 0;
    padding: 7px 14px;
    font-weight: 700;
}}
QPushButton:hover {{
    background: {btn_hover};
    border-top-color: {HILITE};
    border-left-color: {HILITE};
}}
QPushButton:pressed {{
    background: {CARD_ACTIVE};
    border: 2px solid {HILITE};
    border-top-color: {SHADOW};
    border-left-color: {SHADOW};
}}
QPushButton:disabled {{
    color: {TEXT_MUTED};
    background: {disabled_bg};
    border: 2px solid {SHADOW};
    border-top-color: {HILITE};
    border-left-color: {HILITE};
}}

QPushButton#Primary {{
    background: {solid};
    color: {on_a};
    border: 2px solid {solid_dark};
    border-top-color: {solid_light};
    border-left-color: {solid_light};
    border-radius: 0;
    padding: 7px 14px;
    font-weight: 700;
}}
QPushButton#Primary:hover {{
    background: {solid_hover};
    border-top-color: {mix(solid, "#ffffff", 0.55)};
    border-left-color: {mix(solid, "#ffffff", 0.55)};
}}
QPushButton#Primary:pressed {{
    background: {solid_press};
    border: 2px solid {solid_light};
    border-top-color: {solid_dark};
    border-left-color: {solid_dark};
}}
QPushButton#Primary:disabled {{
    background: {mix(solid, BG, 0.72)};
    border: 2px solid {mix(solid, BG, 0.55)};
    border-top-color: {mix(solid, BG, 0.35)};
    border-left-color: {mix(solid, BG, 0.35)};
    color: {mix(on_a, BG, 0.45)};
}}

QPushButton#Danger {{
    background: {DANGER};
    color: #ffffff;
    border: 2px solid {mix(DANGER, "#000000", 0.35)};
    border-top-color: {mix(DANGER, "#ffffff", 0.40)};
    border-left-color: {mix(DANGER, "#ffffff", 0.40)};
    border-radius: 0;
    font-weight: 700;
}}
QPushButton#Danger:hover {{
    background: {mix(DANGER, "#ffffff", 0.12)};
}}

QPushButton#Ghost {{
    background: transparent;
    border: 2px solid transparent;
    color: {TEXT_DIM};
    padding: 6px 10px;
}}
QPushButton#Ghost:hover {{
    background: {soft};
    color: {ink};
    border-color: {a};
}}

QPushButton#Play {{
    background: {solid};
    color: {on_a};
    border: 3px solid {solid_dark};
    border-top-color: {solid_light};
    border-left-color: {solid_light};
    border-radius: 0;
    font-size: 18px;
    font-weight: 800;
    padding: 13px 10px;
}}
QPushButton#Play:hover {{
    background: {solid_hover};
    border-top-color: {mix(solid, "#ffffff", 0.55)};
    border-left-color: {mix(solid, "#ffffff", 0.55)};
}}
QPushButton#Play:pressed {{
    background: {solid_press};
    border: 3px solid {solid_light};
    border-top-color: {solid_dark};
    border-left-color: {solid_dark};
}}
QPushButton#Play:disabled {{
    background: {CARD};
    color: {TEXT_MUTED};
    border: 3px solid {SHADOW};
    border-top-color: {HILITE};
    border-left-color: {HILITE};
}}

QPushButton#Accent {{
    background: {soft};
    color: {ink};
    border: 2px solid {a};
    border-radius: 0;
    font-weight: 700;
}}
QPushButton#Accent:hover {{
    background: {soft_hover};
    color: {ink};
    border-color: {a};
}}

QPushButton#Chip {{
    background: {CARD};
    color: {TEXT_DIM};
    border: 2px solid {SHADOW};
    border-top-color: {HILITE};
    border-left-color: {HILITE};
    border-radius: 0;
    padding: 4px 11px;
    font-weight: 700;
    font-size: 12px;
}}
QPushButton#Chip:hover {{
    color: {TEXT};
    background: {btn_hover};
}}
QPushButton#Chip:checked {{
    background: {soft};
    color: {ink};
    border-color: {a};
}}
QPushButton#Chip:checked:hover {{
    background: {soft_hover};
    color: {ink};
    border-color: {a};
}}
QPushButton#Chip:disabled {{
    color: {TEXT_MUTED};
    border-color: {SHADOW};
    background: {disabled_bg};
}}

QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox {{
    background: {input_bg};
    color: {TEXT};
    border: 2px solid {HILITE};
    border-top-color: {SHADOW};
    border-left-color: {SHADOW};
    border-radius: 0;
    padding: 9px 12px;
    selection-background-color: {solid};
    selection-color: {on_a};
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QSpinBox:focus {{
    border-color: {a};
    background: {input_focus_bg};
}}
QLineEdit#AccentHex {{
    font-family: "Monocraft", "Cascadia Code", "JetBrains Mono", "Consolas", monospace;
    padding: 6px 10px;
}}
QLineEdit#AccentHex[invalid="true"],
QLineEdit#AccentHex[invalid="true"]:focus {{
    border-color: {DANGER};
}}
QLineEdit::placeholder {{ color: {TEXT_MUTED}; }}

QComboBox {{
    background: {input_bg};
    color: {TEXT};
    border: 2px solid {HILITE};
    border-top-color: {SHADOW};
    border-left-color: {SHADOW};
    border-radius: 0;
    padding: 8px 12px;
    min-height: 20px;
}}
QComboBox:hover {{ border-color: {mix(BORDER, a, 0.45)}; }}
QComboBox:focus, QComboBox:on {{ border-color: {a}; }}
QComboBox::drop-down {{
    border: none;
    width: 26px;
    subcontrol-origin: padding;
    subcontrol-position: center right;
}}
QComboBox::down-arrow {{
    image: none;
    width: 0px;
    height: 0px;
}}
QComboBox QAbstractItemView {{
    background: {CARD};
    color: {TEXT};
    border: 2px solid {OUTLINE};
    border-radius: 0;
    selection-background-color: {soft};
    selection-color: {TEXT};
    padding: 4px;
    outline: 0;
}}

QProgressBar {{
    background: {input_bg};
    border: 2px solid {HILITE};
    border-top-color: {SHADOW};
    border-left-color: {SHADOW};
    border-radius: 0;
    height: 10px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    background: {a};
    border-radius: 0;
}}

QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{
    background: transparent;
    width: 14px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {BORDER};
    border: 2px solid {SHADOW};
    border-top-color: {HILITE};
    border-left-color: {HILITE};
    border-radius: 0;
    min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{ background: {a}; }}
QScrollBar:horizontal {{
    background: transparent;
    height: 14px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: {BORDER};
    border: 2px solid {SHADOW};
    border-top-color: {HILITE};
    border-left-color: {HILITE};
    border-radius: 0;
    min-width: 30px;
}}
QScrollBar::handle:horizontal:hover {{ background: {a}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

QSplitter::handle {{
    background: transparent;
}}
QSplitter::handle:vertical {{
    height: 8px;
}}

QCheckBox, QRadioButton {{ spacing: 10px; color: {TEXT}; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 19px; height: 19px;
    border: 2px solid {HILITE};
    border-top-color: {SHADOW};
    border-left-color: {SHADOW};
    background: {input_bg};
}}
QCheckBox::indicator {{ border-radius: 0; }}
QRadioButton::indicator {{ border-radius: 10px; }}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {a}; }}
QCheckBox::indicator:checked {{
    background: {a};
    border-color: {a};
    image: none;
}}
QCheckBox::indicator:checked:hover {{ background: {a_hover}; border-color: {a_hover}; }}
QCheckBox::indicator:unchecked:hover {{ background: {input_focus_bg}; }}
QRadioButton::indicator:checked {{
    background: {a};
    border: 5px solid {input_bg};
}}

QSlider::groove:horizontal {{
    height: 6px;
    background: {input_bg};
    border: 2px solid {HILITE};
    border-top-color: {SHADOW};
    border-left-color: {SHADOW};
    border-radius: 0;
}}
QSlider::sub-page:horizontal {{
    background: {a};
    border-radius: 0;
}}
QSlider::handle:horizontal {{
    background: {HILITE};
    width: 14px; height: 14px;
    margin: -7px 0;
    border-radius: 0;
    border: 2px solid {OUTLINE};
}}
QSlider::handle:horizontal:hover {{ background: {a}; }}

QListWidget, QTreeWidget, QTableWidget {{
    background: {CARD};
    color: {TEXT};
    border: 2px solid {HILITE};
    border-top-color: {SHADOW};
    border-left-color: {SHADOW};
    border-radius: 0;
    outline: 0;
    padding: 3px;
}}
QListWidget::item {{
    border-radius: 0;
    padding: 3px;
    margin: 1px 0;
}}
QListWidget::item:hover {{ background: {CARD_HOVER}; }}
QListWidget::item:selected, QTreeWidget::item:selected, QTableWidget::item:selected {{
    background: {soft};
    color: {TEXT};
}}
QListWidget::item:selected:hover, QTreeWidget::item:selected:hover,
QTableWidget::item:selected:hover {{
    background: {soft_hover};
}}

QMenu {{
    background: {CARD};
    border: 2px solid {OUTLINE};
    border-radius: 0;
    padding: 5px;
}}
QMenu::item {{
    padding: 6px 22px 6px 12px;
    border-radius: 0;
}}
QMenu::item:selected {{ background: {soft}; color: {ink}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 5px 8px; }}

QDialog {{ background: {BG}; }}
QMessageBox {{ background: {BG}; }}
QMessageBox QLabel {{ color: {TEXT}; font-size: 13px; }}

QTabWidget::pane {{
    border: 2px solid {SHADOW};
    border-top-color: {HILITE};
    border-left-color: {HILITE};
    border-radius: 0;
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {TEXT_DIM};
    padding: 9px 18px;
    margin-right: 4px;
    border: 2px solid transparent;
    border-radius: 0;
    font-weight: 700;
}}
QTabBar::tab:hover {{ background: {CARD_HOVER}; color: {TEXT}; }}
QTabBar::tab:selected, QTabBar::tab:selected:hover {{
    background: {soft};
    color: {ink};
    border-color: {a};
}}
"""
    return _sanitize_css(css)


def stylesheet(accent_name: str = "blue") -> str:
    if is_minecraft():
        return _minecraft_stylesheet(accent_name)
    return _fimple_stylesheet(accent_name)


def _sanitize_css(css: str) -> str:
    if not css.strip():
        return ""

    def fix_url(m) -> str:
        return 'url("%s")' % m.group(1).replace("\\", "/")

    css = re.sub(r'url\(\s*["\']?([^"\')]+)["\']?\s*\)', fix_url, css)

    while css.count("{") > css.count("}") and "}" in css:
        cut = css.rfind("}")
        utils.log(f"QSS: обрезаю незакрытый блок с позиции {cut}", "WARN")
        css = css[:cut + 1]
    while css.count("}") > css.count("{") and "{" in css:
        cut = css.find("}")
        utils.log(f"QSS: лишняя скобка в позиции {cut}, обрезаю", "WARN")
        css = css[:cut]

    css_masked = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    for sel in re.findall(r"([^{}]*)\{", css_masked):
        s = sel.strip()
        if s and not s.startswith(("Q", "#", "*", ".")):
            utils.log(f"QSS: подозрительный селектор {s[:40]!r}", "WARN")

    if css.count("{") != css.count("}"):
        utils.log("QSS: не удалось починить, стили отключены", "ERROR")
        return ""
    return css
