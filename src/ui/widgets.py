"""
widgets.py — Reusable custom widgets for the Battery Fleet Manager.

Provides KPI cards, status badges, SOH bars, and alert items.
Ultra-dark + vivid orange + purple design system.
"""

from __future__ import annotations

from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QProgressBar, QSizePolicy, QVBoxLayout, QWidget,
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPainter, QColor, QPen, QLinearGradient

from ui.theme import COLORS, soh_color, severity_color, status_color


# ─── KPI Card ─────────────────────────────────────────────────────────────

class KPICard(QFrame):
    """
    A compact KPI card: big number + label + optional subtitle.
    Features a subtle top-border accent line on hover.
    """

    def __init__(self, label: str, value: str = "—", color: str | None = None, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.Box)
        self.setStyleSheet(f"""
            KPICard {{
                background-color: {COLORS['bg_tertiary']};
                border: 1px solid {COLORS['border']};
                border-radius: 12px;
            }}
            KPICard:hover {{
                border-color: {COLORS['border_light']};
            }}
        """)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(105)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(4)

        # Label
        self._label_widget = QLabel(label.upper())
        self._label_widget.setStyleSheet(f"""
            font-size: 10px; font-weight: 700;
            color: {COLORS['text_disabled']};
            letter-spacing: 1.2px;
            background: transparent;
        """)
        layout.addWidget(self._label_widget)

        # Value
        val_color = color or COLORS["text_primary"]
        self._value_widget = QLabel(value)
        self._value_widget.setStyleSheet(f"""
            font-size: 30px; font-weight: 800;
            color: {val_color};
            background: transparent;
            letter-spacing: -0.5px;
        """)
        layout.addWidget(self._value_widget)

        # Subtitle
        self._sub_widget = QLabel("")
        self._sub_widget.setStyleSheet(f"""
            font-size: 11px; color: {COLORS['text_disabled']};
            background: transparent;
        """)
        layout.addWidget(self._sub_widget)

    def set_value(self, value: str, color: str | None = None):
        c = color or COLORS["text_primary"]
        self._value_widget.setText(value)
        self._value_widget.setStyleSheet(f"""
            font-size: 30px; font-weight: 800;
            color: {c};
            background: transparent;
            letter-spacing: -0.5px;
        """)

    def set_subtitle(self, text: str):
        self._sub_widget.setText(text)


# ─── Status Badge ─────────────────────────────────────────────────────────

class StatusBadge(QLabel):
    """Colored pill badge for battery status."""

    def __init__(self, status: str, parent=None):
        super().__init__(parent)
        self.set_status(status)

    def set_status(self, status: str):
        color = status_color(status)
        self.setText(status.capitalize())
        self.setStyleSheet(f"""
            background-color: {color}18;
            color: {color};
            border: 1px solid {color}35;
            border-radius: 10px;
            padding: 3px 10px;
            font-size: 10px;
            font-weight: 700;
            letter-spacing: 0.5px;
        """)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedHeight(22)


# ─── SOH Bar ──────────────────────────────────────────────────────────────

class SOHBar(QWidget):
    """Thin horizontal bar showing SOH percentage with color coding."""

    def __init__(self, soh: float | None = None, parent=None):
        super().__init__(parent)
        self.setFixedHeight(22)
        self.setMinimumWidth(120)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setTextVisible(False)
        self._bar.setFixedHeight(6)
        layout.addWidget(self._bar, stretch=1)

        self._label = QLabel("—")
        self._label.setStyleSheet(
            f"font-size: 12px; font-weight: 700; font-family: {COLORS.get('_mono','Consolas')};"
            f"background: transparent;"
        )
        self._label.setFixedWidth(52)
        self._label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._label)

        if soh is not None:
            self.set_soh(soh)

    def set_soh(self, soh: float | None):
        if soh is None:
            self._bar.setValue(0)
            self._label.setText("—")
            self._label.setStyleSheet(
                f"font-size: 12px; font-weight: 700; color: {COLORS['text_disabled']};"
                f"background: transparent;"
            )
            self._bar.setStyleSheet(f"""
                QProgressBar {{ background: {COLORS['bg_input']}; border: none; border-radius: 3px; }}
                QProgressBar::chunk {{ background: {COLORS['text_disabled']}; border-radius: 3px; }}
            """)
            return

        color = soh_color(soh)
        self._bar.setValue(min(int(soh), 100))
        self._label.setText(f"{soh:.1f}%")
        self._label.setStyleSheet(
            f"font-size: 12px; font-weight: 700; color: {color}; background: transparent;"
        )
        self._bar.setStyleSheet(f"""
            QProgressBar {{ background: {COLORS['bg_input']}; border: none; border-radius: 3px; }}
            QProgressBar::chunk {{ background: {color}; border-radius: 3px; }}
        """)


# ─── Alert Item ───────────────────────────────────────────────────────────

class AlertItem(QFrame):
    """A single alert row with colored left border by severity."""

    def __init__(self, alert: dict, parent=None):
        super().__init__(parent)
        self.alert_data = alert
        severity = alert.get("severity", "info")
        color = severity_color(severity)

        self.setStyleSheet(f"""
            AlertItem {{
                background-color: {COLORS['bg_tertiary']};
                border-left: 3px solid {color};
                border-radius: 6px;
                margin: 2px 0;
            }}
            AlertItem:hover {{
                background-color: {COLORS['bg_hover']};
            }}
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(10)

        # Severity dot
        dot = QLabel()
        dot.setFixedSize(8, 8)
        dot.setStyleSheet(f"background-color: {color}; border-radius: 4px;")
        layout.addWidget(dot)

        # Content
        content = QVBoxLayout()
        content.setSpacing(2)

        header_layout = QHBoxLayout()
        battery_lbl = QLabel(alert.get("battery_id", ""))
        battery_lbl.setStyleSheet(
            f"font-weight: 700; font-size: 12px; color: {COLORS['text_primary']};"
            f"background: transparent;"
        )
        header_layout.addWidget(battery_lbl)

        sev_lbl = QLabel(severity.upper())
        sev_lbl.setStyleSheet(
            f"font-size: 10px; font-weight: 700; color: {color};"
            f"background: transparent; letter-spacing: 0.5px;"
        )
        header_layout.addWidget(sev_lbl)
        header_layout.addStretch()
        content.addLayout(header_layout)

        msg_lbl = QLabel(alert.get("message", ""))
        msg_lbl.setStyleSheet(
            f"font-size: 11px; color: {COLORS['text_secondary']}; background: transparent;"
        )
        msg_lbl.setWordWrap(True)
        content.addWidget(msg_lbl)

        layout.addLayout(content, stretch=1)


# ─── Section Header ───────────────────────────────────────────────────────

class SectionHeader(QWidget):
    """A section title with optional right-side widget."""

    def __init__(self, title: str, right_widget: QWidget | None = None, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 6)

        lbl = QLabel(title)
        lbl.setStyleSheet(f"""
            font-size: 13px; font-weight: 700;
            color: {COLORS['text_primary']};
            background: transparent;
        """)
        layout.addWidget(lbl)
        layout.addStretch()

        if right_widget:
            layout.addWidget(right_widget)


# ─── Card Container ───────────────────────────────────────────────────────

class Card(QFrame):
    """Generic card container with rounded corners, subtle border."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(f"""
            Card {{
                background-color: {COLORS['bg_tertiary']};
                border: 1px solid {COLORS['border']};
                border-radius: 12px;
            }}
        """)

    def get_layout(self) -> QVBoxLayout:
        """Get or create the card's VBoxLayout."""
        if self.layout() is None:
            lay = QVBoxLayout(self)
            lay.setContentsMargins(18, 18, 18, 18)
            lay.setSpacing(10)
            return lay
        return self.layout()  # type: ignore[return-value]


# ─── Accent Divider ───────────────────────────────────────────────────────

class AccentDivider(QWidget):
    """A 1px horizontal line in the border color."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(1)
        self.setStyleSheet(f"background-color: {COLORS['border_light']};")
