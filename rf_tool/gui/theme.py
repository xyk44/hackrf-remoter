"""Modern koyu RF laboratuvar teması (QSS)."""

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #11161d;
    color: #dbe4ee;
    font-family: "Inter", "Segoe UI", "DejaVu Sans", sans-serif;
    font-size: 12px;
}

QMenuBar {
    background-color: #0c1016;
    color: #dbe4ee;
    border-bottom: 1px solid #222c38;
}
QMenuBar::item:selected {
    background-color: #1f2b3a;
}
QMenu {
    background-color: #151c26;
    border: 1px solid #2a3646;
}
QMenu::item:selected {
    background-color: #21405a;
}

QTabWidget::pane {
    border: 1px solid #222c38;
    background-color: #11161d;
    top: -1px;
}
QTabBar::tab {
    background-color: #151c26;
    color: #93a4b7;
    padding: 8px 18px;
    border: 1px solid #222c38;
    border-bottom: none;
    margin-right: 2px;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #1b2532;
    color: #38bdf8;
    border-bottom: 2px solid #38bdf8;
}
QTabBar::tab:hover:!selected {
    color: #dbe4ee;
    background-color: #18212d;
}

QGroupBox {
    background-color: #151c26;
    border: 1px solid #24303e;
    border-radius: 6px;
    margin-top: 12px;
    padding: 10px 8px 8px 8px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
    color: #7dd3fc;
}

QPushButton {
    background-color: #1e2937;
    color: #e2e8f0;
    border: 1px solid #314154;
    border-radius: 5px;
    padding: 6px 12px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #263447;
    border-color: #47607c;
}
QPushButton:pressed {
    background-color: #17202b;
}
QPushButton:checked {
    background-color: #123650;
    border-color: #38bdf8;
    color: #7dd3fc;
}
QPushButton:disabled {
    color: #5c6d80;
    background-color: #141a22;
    border-color: #202935;
}

QPushButton#primaryBtn {
    background-color: #0284c7;
    border-color: #0ea5e9;
    color: #ffffff;
    font-weight: 700;
    padding: 8px 14px;
}
QPushButton#primaryBtn:hover {
    background-color: #0ea5e9;
}
QPushButton#stopBtn {
    background-color: #b91c1c;
    border-color: #ef4444;
    color: #ffffff;
    font-weight: 700;
    padding: 8px 14px;
}
QPushButton#stopBtn:hover {
    background-color: #dc2626;
}
QPushButton#runScriptBtn {
    background-color: #15803d;
    border-color: #22c55e;
    color: #ffffff;
    font-weight: 700;
}
QPushButton#runScriptBtn:hover {
    background-color: #16a34a;
}
QPushButton#presetBtn {
    padding: 4px 6px;
    font-size: 11px;
    background-color: #19222e;
}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit, QListWidget {
    background-color: #0d1218;
    color: #e2e8f0;
    border: 1px solid #2a3748;
    border-radius: 4px;
    padding: 4px 6px;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {
    border-color: #38bdf8;
}
QComboBox::drop-down {
    border: none;
    width: 20px;
}
QComboBox QAbstractItemView {
    background-color: #151c26;
    color: #e2e8f0;
    selection-background-color: #1d4e6f;
    border: 1px solid #314154;
}

QCheckBox {
    spacing: 6px;
    color: #cbd5e1;
}
QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border-radius: 3px;
    border: 1px solid #3d4f63;
    background-color: #0d1218;
}
QCheckBox::indicator:checked {
    background-color: #0284c7;
    border-color: #38bdf8;
}

QSlider::groove:horizontal {
    height: 5px;
    background: #24303e;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #38bdf8;
    border: 1px solid #7dd3fc;
    width: 13px;
    margin: -4px 0;
    border-radius: 6px;
}
QSlider::sub-page:horizontal {
    background: #0284c7;
    border-radius: 2px;
}

QScrollArea {
    border: none;
    background-color: transparent;
}
QScrollBar:vertical {
    background: #0e1319;
    width: 10px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #2a3748;
    min-height: 24px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: #3b4d63;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QScrollBar:horizontal {
    background: #0e1319;
    height: 10px;
    margin: 0;
}
QScrollBar::handle:horizontal {
    background: #2a3748;
    min-width: 24px;
    border-radius: 4px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0;
}

QSplitter::handle {
    background-color: #222c38;
}
QSplitter::handle:horizontal {
    width: 3px;
}
QSplitter::handle:vertical {
    height: 3px;
}

QStatusBar {
    background-color: #0c1016;
    color: #93a4b7;
    border-top: 1px solid #222c38;
}

QLabel#badgeOk {
    background-color: #052e1c;
    color: #4ade80;
    border: 1px solid #166534;
    border-radius: 4px;
    padding: 3px 8px;
    font-weight: 600;
}
QLabel#badgeSim {
    background-color: #2b2109;
    color: #fbbf24;
    border: 1px solid #92400e;
    border-radius: 4px;
    padding: 3px 8px;
    font-weight: 600;
}
QLabel#badgeOff {
    background-color: #23181a;
    color: #f87171;
    border: 1px solid #7f1d1d;
    border-radius: 4px;
    padding: 3px 8px;
    font-weight: 600;
}
QLabel#statValue {
    color: #e2e8f0;
    font-family: "JetBrains Mono", "Fira Code", "DejaVu Sans Mono", "Consolas", monospace;
    font-size: 11px;
    padding: 2px 6px;
    background-color: #151c26;
    border: 1px solid #222c38;
    border-radius: 3px;
}
"""
