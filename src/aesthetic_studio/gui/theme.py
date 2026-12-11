"""Central visual tokens and stylesheet for the desktop application shell."""

APP_STYLESHEET = """
QMainWindow {
    background: #111218;
    color: #e8e7ed;
}
QWidget#appShell, QWidget#workspace {
    background: #111218;
    color: #e8e7ed;
}
QFrame#sidebar {
    background: #171820;
    border-right: 1px solid #292a35;
}
QLabel#brandMark {
    background: #8c78d8;
    color: #111218;
    border-radius: 10px;
    min-width: 34px;
    max-width: 34px;
    min-height: 34px;
    max-height: 34px;
    font-size: 17pt;
    font-weight: 700;
}
QLabel#brandName {
    color: #f1eff7;
    font-size: 10pt;
    font-weight: 650;
}
QLabel#brandSubtitle, QLabel#navigationLabel, QLabel#sidebarFooter {
    color: #858493;
    font-size: 7pt;
    font-weight: 650;
    letter-spacing: 1px;
}
QLabel#navigationLabel {
    padding-left: 8px;
}
QLabel#sidebarFooter {
    border-top: 1px solid #292a35;
    padding: 14px 6px 0 6px;
}
QListWidget#workspaceNavigation {
    background: transparent;
    border: 0;
    outline: 0;
    color: #b9b8c5;
    font-size: 9pt;
}
QListWidget#workspaceNavigation::item {
    min-height: 38px;
    padding: 0 10px;
    border-radius: 7px;
    margin: 1px 0;
}
QListWidget#workspaceNavigation::item:hover {
    background: #242531;
    color: #f3f0fb;
}
QListWidget#workspaceNavigation::item:selected {
    background: #302b43;
    color: #d7cbff;
    font-weight: 650;
    border-left: 3px solid #a28ce9;
    padding-left: 7px;
}
QFrame#projectHeader {
    background: #191a23;
    border: 1px solid #292a36;
    border-radius: 12px;
}
QLabel#eyebrow {
    color: #9c91c5;
    font-size: 7pt;
    font-weight: 700;
    letter-spacing: 1.2px;
}
QLabel#projectHeading {
    color: #f3f1f8;
    font-size: 17pt;
    font-weight: 650;
}
QLabel#projectSummary {
    color: #9998a7;
    font-size: 8pt;
}
QLabel#workspaceContext {
    background: #282536;
    color: #c9bdf2;
    border: 1px solid #3a354e;
    border-radius: 6px;
    padding: 6px 9px;
    font-size: 7pt;
    font-weight: 700;
    letter-spacing: 1px;
}
QPushButton#navigationToggle {
    background: #22232e;
    color: #bdb9ca;
    border: 1px solid #373744;
    border-radius: 7px;
    padding: 7px 10px;
    font-size: 8pt;
}
QPushButton#navigationToggle:hover {
    background: #302b43;
    color: #eee9ff;
    border-color: #62568b;
}
QPushButton#primaryAction {
    background: #8c78d8;
    color: #111218;
    border: 0;
    border-radius: 7px;
    padding: 8px 16px;
    font-size: 9pt;
    font-weight: 650;
}
QPushButton#primaryAction:hover {
    background: #a18ee8;
}
QPushButton#primaryAction:pressed {
    background: #7562bd;
}
QTabWidget#workspacePages::pane {
    border: 0;
    background: transparent;
}
QWidget#timelineCanvasRegion {
    background: #171820;
    border: 1px solid #2d2e3a;
    border-radius: 9px;
}
QWidget#timelineInspector {
    background: #191a23;
    border: 1px solid #30313d;
    border-radius: 9px;
}
QLabel#timelineSectionHeading {
    color: #e8e4f2;
    font-size: 10pt;
    font-weight: 650;
    padding: 2px 0;
}
QSplitter#timelineWorkspaceSplitter::handle:vertical,
QSplitter#timelineDetailSplitter::handle:horizontal {
    background: #30313d;
}
QSplitter#timelineWorkspaceSplitter::handle:vertical {
    height: 7px;
    margin: 1px 5px;
}
QSplitter#timelineDetailSplitter::handle:horizontal {
    width: 7px;
    margin: 5px 1px;
}
QTableWidget#timelineClipTable {
    border-radius: 9px;
    gridline-color: #2b2c37;
}
QStatusBar {
    background: #171820;
    color: #9695a3;
    border-top: 1px solid #292a35;
    font-size: 8pt;
}
QMenuBar {
    background: #171820;
    color: #d6d4df;
}
QMenuBar::item:selected, QMenu::item:selected {
    background: #302b43;
}
QMenu {
    background: #1c1d27;
    color: #e8e7ed;
    border: 1px solid #343543;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit {
    background: #20212b;
    color: #e8e7ed;
    border: 1px solid #383946;
    border-radius: 6px;
    padding: 5px 7px;
    selection-background-color: #65549e;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QTextEdit:focus, QPlainTextEdit:focus {
    border: 1px solid #8c78d8;
}
QPushButton {
    background: #292a36;
    color: #e2e0e9;
    border: 1px solid #3a3b49;
    border-radius: 6px;
    padding: 6px 10px;
}
QPushButton:hover {
    background: #343543;
    border-color: #62568b;
}
QPushButton:disabled {
    color: #686977;
    background: #20212a;
    border-color: #2b2c37;
}
QTableWidget, QTreeWidget, QListView, QTableView {
    background: #191a23;
    alternate-background-color: #20212b;
    color: #dedce6;
    gridline-color: #30313d;
    border: 1px solid #30313d;
    selection-background-color: #39334f;
    selection-color: #f4f0ff;
}
QHeaderView::section {
    background: #22232e;
    color: #aaa8b7;
    border: 0;
    border-bottom: 1px solid #363744;
    padding: 6px;
    font-weight: 600;
}
QScrollBar:vertical, QScrollBar:horizontal {
    background: #171820;
    border: 0;
    margin: 0;
}
QScrollBar:vertical {
    width: 10px;
}
QScrollBar:horizontal {
    height: 10px;
}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #454552;
    border-radius: 4px;
    min-height: 24px;
    min-width: 24px;
}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {
    background: #696579;
}
QScrollBar::add-line, QScrollBar::sub-line {
    width: 0;
    height: 0;
}
QToolTip {
    background: #292a36;
    color: #f1eff7;
    border: 1px solid #555365;
    padding: 5px;
}
"""
