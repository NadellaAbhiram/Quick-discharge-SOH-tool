"""
theme.py — Aereo Battery Fleet Manager theme and styling.

Ultra-dark design system: near-black backgrounds, vivid orange primary
accent, purple secondary, with Albert Sans / Segoe UI typography.
"""

from __future__ import annotations

# ─── Color Tokens ─────────────────────────────────────────────────────────

COLORS = {
    # Background layers (near-black stack)
    "bg_primary":     "#07070A",    # Main app background
    "bg_secondary":   "#0E0E14",    # Sidebar / top-bar panels
    "bg_tertiary":    "#14141C",    # Cards
    "bg_input":       "#1A1A25",    # Inputs / table row alt
    "bg_hover":       "#1E1E2E",    # Hover state
    "bg_selected":    "#23233A",    # Selected state

    # Text
    "text_primary":   "#E4E4F0",    # Main text
    "text_secondary": "#9090A8",    # Muted text
    "text_disabled":  "#555568",    # Disabled / placeholders

    # Primary accent — Vivid Orange
    "accent":         "#FF6B00",    # Primary orange accent
    "accent_hover":   "#FF8C38",    # Lighter orange on hover
    "accent_muted":   "#1F1100",    # Very dark orange tint (backgrounds)
    "accent_border":  "#3D2200",    # Orange border tint

    # Secondary accent — Purple
    "purple":         "#8B5CF6",    # Purple secondary
    "purple_hover":   "#9D6EF8",
    "purple_muted":   "#130E1A",    # Dark purple tint
    "purple_border":  "#2A1A4A",

    # Status / SOH colors
    "green":          "#22C55E",    # Excellent (≥90%)
    "green_bg":       "#0A2310",
    "lime":           "#84CC16",    # Good (80–89%)
    "lime_bg":        "#111A06",
    "yellow":         "#EAB308",    # Fair (70–79%)
    "yellow_bg":      "#1E1A06",
    "orange_status":  "#F97316",    # Poor (60–69%)  — kept separate from accent
    "orange":         "#F97316",    # Alias for orange_status (backwards compat)
    "orange_bg":      "#1F1000",
    "red":            "#EF4444",    # Critical (<60%)
    "red_bg":         "#1F0A0A",

    # Borders
    "border":         "#111118",    # Default border (very dark)
    "border_light":   "#1D1D28",    # Slightly lighter border

    # Misc
    "scrollbar":      "#2A2A38",
}

# ─── Typography ───────────────────────────────────────────────────────────

# Albert Sans is the primary font; falls back gracefully to Segoe UI on
# Windows systems where it may not be installed.
FONT_FAMILY = "Albert Sans, Segoe UI, Inter, system-ui, sans-serif"
FONT_MONO   = "JetBrains Mono, Consolas, Courier New, monospace"

# ─── Global Stylesheet ───────────────────────────────────────────────────

GLOBAL_STYLE = f"""
/* ── Global Reset ──────────────────────────────────────────────── */
QWidget {{
    background-color: {COLORS['bg_primary']};
    color: {COLORS['text_primary']};
    font-family: {FONT_FAMILY};
    font-size: 13px;
    border: none;
}}

/* ── Cards / Panels ────────────────────────────────────────────── */
QFrame[frameShape="1"] {{
    background-color: {COLORS['bg_tertiary']};
    border: 1px solid {COLORS['border']};
    border-radius: 12px;
}}

/* ── Labels ────────────────────────────────────────────────────── */
QLabel {{
    background: transparent;
    padding: 0px;
}}
QLabel[class="heading"] {{
    font-size: 20px;
    font-weight: 800;
    color: {COLORS['text_primary']};
    letter-spacing: -0.5px;
}}
QLabel[class="subheading"] {{
    font-size: 14px;
    font-weight: 500;
    color: {COLORS['text_secondary']};
}}
QLabel[class="kpi-value"] {{
    font-size: 32px;
    font-weight: 800;
    color: {COLORS['text_primary']};
    letter-spacing: -0.5px;
}}
QLabel[class="kpi-label"] {{
    font-size: 10px;
    font-weight: 700;
    color: {COLORS['text_disabled']};
    text-transform: uppercase;
    letter-spacing: 1px;
}}

/* ── Buttons ───────────────────────────────────────────────────── */
QPushButton {{
    background-color: {COLORS['accent']};
    color: #ffffff;
    border: none;
    border-radius: 6px;
    padding: 8px 18px;
    font-weight: 700;
    font-size: 13px;
    min-height: 20px;
}}
QPushButton:hover {{
    background-color: {COLORS['accent_hover']};
}}
QPushButton:pressed {{
    background-color: {COLORS['accent_muted']};
    color: {COLORS['accent']};
    border: 1px solid {COLORS['accent_border']};
}}
QPushButton:disabled {{
    background-color: {COLORS['bg_input']};
    color: {COLORS['text_disabled']};
}}
QPushButton[class="secondary"] {{
    background-color: {COLORS['bg_input']};
    color: {COLORS['text_primary']};
    border: 1px solid {COLORS['border_light']};
}}
QPushButton[class="secondary"]:hover {{
    background-color: {COLORS['bg_hover']};
    border-color: rgba(255,255,255,0.12);
}}
QPushButton[class="danger"] {{
    background-color: {COLORS['red']};
    color: #ffffff;
}}
QPushButton[class="danger"]:hover {{
    background-color: #d63030;
}}
QPushButton[class="success"] {{
    background-color: {COLORS['green']};
    color: {COLORS['bg_primary']};
}}
QPushButton[class="success"]:hover {{
    background-color: #1DAD50;
}}
QPushButton[class="purple"] {{
    background-color: {COLORS['purple']};
    color: #ffffff;
}}
QPushButton[class="purple"]:hover {{
    background-color: {COLORS['purple_hover']};
}}
QPushButton[class="outline"] {{
    background-color: transparent;
    color: {COLORS['accent']};
    border: 1px solid {COLORS['accent_border']};
}}
QPushButton[class="outline"]:hover {{
    background-color: {COLORS['accent_muted']};
}}

/* ── Inputs ────────────────────────────────────────────────────── */
QLineEdit, QTextEdit, QSpinBox, QDoubleSpinBox {{
    background-color: {COLORS['bg_input']};
    color: {COLORS['text_primary']};
    border: 1px solid {COLORS['border_light']};
    border-radius: 6px;
    padding: 8px 12px;
    font-size: 13px;
    selection-background-color: {COLORS['accent_muted']};
}}
QLineEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border-color: {COLORS['accent']};
    background-color: {COLORS['bg_hover']};
}}
QLineEdit:disabled {{
    background-color: {COLORS['bg_tertiary']};
    color: {COLORS['text_disabled']};
}}
QLineEdit::placeholder {{
    color: {COLORS['text_disabled']};
}}

/* ── ComboBox ──────────────────────────────────────────────────── */
QComboBox {{
    background-color: {COLORS['bg_input']};
    color: {COLORS['text_primary']};
    border: 1px solid {COLORS['border_light']};
    border-radius: 6px;
    padding: 8px 12px;
    font-size: 13px;
    min-width: 100px;
}}
QComboBox:hover {{
    border-color: rgba(255,255,255,0.14);
}}
QComboBox:focus {{
    border-color: {COLORS['accent']};
}}
QComboBox::drop-down {{
    border: none;
    width: 24px;
}}
QComboBox::down-arrow {{
    image: none;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 6px solid {COLORS['text_secondary']};
    margin-right: 8px;
}}
QComboBox QAbstractItemView {{
    background-color: {COLORS['bg_tertiary']};
    color: {COLORS['text_primary']};
    border: 1px solid {COLORS['border_light']};
    border-radius: 6px;
    selection-background-color: {COLORS['accent_muted']};
    outline: none;
    padding: 4px;
}}

/* ── Table ─────────────────────────────────────────────────────── */
QTableWidget, QTableView {{
    background-color: {COLORS['bg_tertiary']};
    alternate-background-color: {COLORS['bg_input']};
    color: {COLORS['text_primary']};
    border: 1px solid {COLORS['border']};
    border-radius: 10px;
    gridline-color: {COLORS['border']};
    selection-background-color: {COLORS['accent_muted']};
    selection-color: {COLORS['accent']};
    font-size: 12px;
}}
QHeaderView::section {{
    background-color: {COLORS['bg_input']};
    color: {COLORS['text_disabled']};
    border: none;
    border-bottom: 1px solid {COLORS['border_light']};
    padding: 8px 12px;
    font-weight: 700;
    font-size: 10px;
    text-transform: uppercase;
    letter-spacing: 0.8px;
}}
QTableWidget::item {{
    padding: 8px 12px;
    border-bottom: 1px solid {COLORS['border']};
}}
QTableWidget::item:selected {{
    background-color: {COLORS['accent_muted']};
    color: {COLORS['accent']};
}}

/* ── ScrollBars ────────────────────────────────────────────────── */
QScrollBar:vertical {{
    background: transparent;
    width: 6px;
    margin: 4px 0;
}}
QScrollBar::handle:vertical {{
    background: {COLORS['scrollbar']};
    border-radius: 3px;
    min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{
    background: {COLORS['border_light']};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 6px;
    margin: 0 4px;
}}
QScrollBar::handle:horizontal {{
    background: {COLORS['scrollbar']};
    border-radius: 3px;
    min-width: 30px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {COLORS['border_light']};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

/* ── Tab Widget ────────────────────────────────────────────────── */
QTabWidget::pane {{
    border: none;
    background: transparent;
}}
QTabBar::tab {{
    background: transparent;
    color: {COLORS['text_secondary']};
    padding: 10px 22px;
    font-weight: 600;
    font-size: 13px;
    border-bottom: 2px solid transparent;
    margin-right: 4px;
}}
QTabBar::tab:selected {{
    color: {COLORS['accent']};
    border-bottom: 2px solid {COLORS['accent']};
}}
QTabBar::tab:hover:!selected {{
    color: {COLORS['text_primary']};
    border-bottom: 2px solid {COLORS['border_light']};
}}

/* ── Progress Bar ──────────────────────────────────────────────── */
QProgressBar {{
    background-color: {COLORS['bg_input']};
    border: none;
    border-radius: 4px;
    text-align: center;
    color: {COLORS['text_primary']};
    font-size: 11px;
    min-height: 8px;
    max-height: 8px;
}}
QProgressBar::chunk {{
    background-color: {COLORS['accent']};
    border-radius: 4px;
}}

/* ── ToolTip ───────────────────────────────────────────────────── */
QToolTip {{
    background-color: {COLORS['bg_tertiary']};
    color: {COLORS['text_primary']};
    border: 1px solid {COLORS['border_light']};
    border-radius: 6px;
    padding: 6px 10px;
    font-size: 12px;
}}

/* ── Group Box ─────────────────────────────────────────────────── */
QGroupBox {{
    background-color: {COLORS['bg_tertiary']};
    border: 1px solid {COLORS['border']};
    border-radius: 10px;
    margin-top: 14px;
    padding: 16px;
    padding-top: 28px;
    font-weight: 700;
    font-size: 12px;
    color: {COLORS['text_secondary']};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 4px 12px;
    color: {COLORS['text_secondary']};
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.8px;
}}

/* ── Slider ────────────────────────────────────────────────────── */
QSlider::groove:horizontal {{
    background: {COLORS['bg_input']};
    height: 6px;
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background: {COLORS['accent']};
    width: 16px;
    height: 16px;
    margin: -5px 0;
    border-radius: 8px;
}}
QSlider::sub-page:horizontal {{
    background: {COLORS['accent']};
    border-radius: 3px;
}}

/* ── Checkbox / Radio ──────────────────────────────────────────── */
QCheckBox, QRadioButton {{
    background: transparent;
    spacing: 8px;
    font-size: 13px;
}}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 18px;
    height: 18px;
    border: 2px solid {COLORS['border_light']};
    border-radius: 4px;
    background: {COLORS['bg_input']};
}}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background: {COLORS['accent']};
    border-color: {COLORS['accent']};
}}
QRadioButton::indicator {{
    border-radius: 9px;
}}

/* ── Splitter ──────────────────────────────────────────────────── */
QSplitter::handle {{
    background: {COLORS['border']};
    width: 1px;
    height: 1px;
}}

/* ── Status Bar ────────────────────────────────────────────────── */
QStatusBar {{
    background: {COLORS['bg_secondary']};
    color: {COLORS['text_secondary']};
    border-top: 1px solid {COLORS['border']};
    font-size: 11px;
    padding: 0 8px;
}}
QStatusBar::item {{
    border: none;
}}

/* ── Menu Bar ──────────────────────────────────────────────────── */
QMenuBar {{
    background-color: {COLORS['bg_secondary']};
    color: {COLORS['text_primary']};
    border-bottom: 1px solid {COLORS['border']};
    padding: 2px 4px;
}}
QMenuBar::item:selected {{
    background-color: {COLORS['bg_hover']};
    border-radius: 4px;
}}
QMenu {{
    background-color: {COLORS['bg_tertiary']};
    color: {COLORS['text_primary']};
    border: 1px solid {COLORS['border_light']};
    border-radius: 8px;
    padding: 4px;
}}
QMenu::item {{
    padding: 7px 16px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background-color: {COLORS['accent_muted']};
    color: {COLORS['accent']};
}}
QMenu::separator {{
    height: 1px;
    background: {COLORS['border']};
    margin: 4px 8px;
}}

/* ── Dialog ────────────────────────────────────────────────────── */
QDialog {{
    background-color: {COLORS['bg_tertiary']};
}}
QDialogButtonBox QPushButton {{
    min-width: 80px;
}}

/* ── Message Box ───────────────────────────────────────────────── */
QMessageBox {{
    background-color: {COLORS['bg_tertiary']};
}}
"""


# ─── SOH Color Helpers ────────────────────────────────────────────────────

def soh_color(soh: float | None) -> str:
    """Return hex color for a given SOH value."""
    if soh is None:
        return COLORS["text_disabled"]
    if soh >= 90:
        return COLORS["green"]
    if soh >= 80:
        return COLORS["lime"]
    if soh >= 70:
        return COLORS["yellow"]
    if soh >= 60:
        return COLORS["orange_status"]
    return COLORS["red"]


def soh_label(soh: float | None) -> str:
    """Return condition label for a given SOH value."""
    if soh is None:
        return "UNTESTED"
    if soh >= 90:
        return "EXCELLENT"
    if soh >= 80:
        return "GOOD"
    if soh >= 70:
        return "FAIR"
    if soh >= 60:
        return "POOR"
    return "CRITICAL"


def severity_color(severity: str) -> str:
    """Return hex color for an alert severity."""
    mapping = {
        "critical": COLORS["red"],
        "urgent":   COLORS["orange_status"],
        "standard": COLORS["yellow"],
        "info":     COLORS["purple"],
    }
    return mapping.get(severity, COLORS["text_secondary"])


def status_color(status: str) -> str:
    """Return hex color for a battery status."""
    mapping = {
        "operational": COLORS["green"],
        "degrading":   COLORS["yellow"],
        "maintenance": COLORS["orange_status"],
        "retired":     COLORS["red"],
    }
    return mapping.get(status, COLORS["text_secondary"])
