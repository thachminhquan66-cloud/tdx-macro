STYLE = """
* { font-family: "Segoe UI", "Noto Sans", sans-serif; font-size: 10pt; }
QMainWindow, QDialog, QMessageBox { background: #14171c; }
QWidget { color: #e3e7ec; }
QLabel[role="hint"] { color: #8d97a5; font-size: 9pt; }
QLabel[role="title"] { font-size: 15pt; font-weight: 600; }
QFrame#side, QFrame#bar { background: #1a1e25; border: none; }
QPushButton, QToolButton { background: #262c36; border: 1px solid #343c49; border-radius: 5px; padding: 6px 12px; }
QPushButton:hover, QToolButton:hover { background: #2f3743; }
QPushButton:focus, QToolButton:focus { border-color: #f0a63a; }
QPushButton:disabled, QToolButton:disabled { color: #626c7a; background: #1d222a; }
QPushButton#slot { text-align: left; padding: 5px 7px; font-size: 9pt; }
QPushButton#slot:checked { background: #3a3222; color: #ffd591; }
QPushButton#run { background: #f0a63a; color: #1b1407; border-color: #f0a63a; font-weight: 600; }
QPushButton#run:hover { background: #ffb950; }
QPushButton#run:disabled { background: #54431f; color: #a08b62; border-color: #54431f; }
QPushButton[active="true"] { background: #c8433f; color: #ffffff; border-color: #c8433f; font-weight: 600; }
QToolButton::menu-indicator, QPushButton::menu-indicator { width: 0; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit {
  background: #0f1216; border: 1px solid #343c49; border-radius: 4px; padding: 4px 6px; selection-background-color: #6b5020; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus { border-color: #f0a63a; }
QComboBox QAbstractItemView, QMenu { background: #1f242c; border: 1px solid #343c49; selection-background-color: #3a4353; }
QMenu::item { padding: 6px 22px; } QMenu::item:selected { background: #3a4353; }
QListWidget, QTableWidget { background: #0f1216; border: 1px solid #262c36; border-radius: 5px; outline: 0;
  alternate-background-color: #12161b; gridline-color: #1f242c; }
QListWidget::item { padding: 7px 8px; border-radius: 4px; }
QListWidget::item:selected, QTableWidget::item:selected { background: #37301f; color: #ffd591; }
QHeaderView::section { background: #1a1e25; color: #8d97a5; border: none; border-bottom: 1px solid #262c36; padding: 6px; }
QTabWidget::pane { border: none; }
QTabBar::tab { padding: 8px 14px; color: #8d97a5; border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #e3e7ec; border-bottom-color: #f0a63a; }
QGroupBox { border: 1px solid #262c36; border-radius: 6px; margin-top: 12px; padding: 12px 10px 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #b5bdc9; }
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button { width: 0; border: none; }
QCheckBox::indicator, QListWidget::indicator { width: 13px; height: 13px; border: 1px solid #667284; border-radius: 3px;
  background: #0f1216; }
QCheckBox::indicator:checked, QListWidget::indicator:checked { background: #f0a63a; border-color: #f0a63a; }
QCheckBox::indicator:focus { border-color: #ffd591; }
QCheckBox:disabled { color: #626c7a; }
QLabel#strip { background: #14171c; color: #f0a63a; border: 1px solid #343c49; border-radius: 4px; padding: 0 8px; }
QToolTip { background: #262c36; color: #e3e7ec; border: 1px solid #343c49; }
"""


def apply(app):
    """Bảng màu tối cho những phần Qt tự vẽ (ô đánh dấu, mũi tên, nền cuộn) rồi mới tới stylesheet."""
    from PySide6.QtGui import QColor, QPalette
    p = QPalette()
    for role, color in ((QPalette.Window, "#14171c"), (QPalette.Base, "#2a313c"), (QPalette.Button, "#343c49"),
                        (QPalette.Text, "#e3e7ec"), (QPalette.WindowText, "#e3e7ec"),
                        (QPalette.ButtonText, "#e3e7ec"), (QPalette.PlaceholderText, "#7f8998"),
                        (QPalette.Highlight, "#f0a63a"), (QPalette.HighlightedText, "#1b1407")):
        p.setColor(role, QColor(color))
    app.setStyle("Fusion")
    app.setPalette(p)
    app.setStyleSheet(STYLE)
