APP_QSS = r"""
* { font-family: "Segoe UI", "Inter", sans-serif; color: #E8EAF5; }
QMainWindow, QDialog, QWidget#Root { background: #080B14; }
QFrame#Sidebar { background: #10101B; border: 1px solid #2A2945; border-radius: 20px; }
QFrame#MainSurface { background: #0C1020; border: 1px solid #2E3654; border-radius: 22px; }
QFrame#GlassCard { background: rgba(28, 32, 54, 235); border: 1px solid #3E4266; border-radius: 16px; }
QFrame#InputGlass { background: #161A29; border: 1px solid #484D6E; border-radius: 18px; }
QLabel#Brand { color: #F7F5FF; font-size: 19px; font-weight: 700; letter-spacing: 1px; }
QLabel#Eyebrow { color: #A7A8C4; font-size: 10px; font-weight: 700; letter-spacing: 2px; }
QLabel#WelcomeTitle { color: #F4F4FC; font-size: 28px; font-weight: 600; }
QLabel#Muted { color: #9296AF; }
QLabel#SectionTitle { color: #E7E8F4; font-size: 13px; font-weight: 600; }

QPushButton { background: #202338; color: #E9EAF8; border: 1px solid #3B3E5C; border-radius: 10px; padding: 9px 13px; }
QPushButton:hover { background: #2E3050; border-color: #7A74C4; }
QPushButton:pressed { background: #1E1D33; }
QPushButton:disabled { color: #64677D; background: #151824; border-color: #26293A; }
QPushButton#Primary { background: #7136B5; border: 1px solid #A370DF; color: white; font-weight: 600; }
QPushButton#Primary:hover { background: #8548CA; }
QPushButton#SidebarAction { text-align: left; background: transparent; border: 0; padding: 10px 12px; color: #B5B6CC; border-radius: 10px; }
QPushButton#SidebarAction:hover { background: #222138; color: white; }
QPushButton#SidebarAction:checked, QPushButton#SidebarAction[activeMode="true"] { background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #302344,stop:1 #20263B); color: #FFFFFF; border: 1px solid #7555A5; }
QLabel#ModeBadge { color:#D9C8FF; background:#211B32; border:1px solid #5B477F; border-radius:11px; padding:8px 12px; font-size:11px; font-weight:650; }
QSplitter::handle { background:#272D45; width:5px; border-radius:2px; }
QSplitter::handle:hover { background:#7255A5; }
QPushButton#QuickAction { text-align: left; background: rgba(34, 37, 60, 225); border: 1px solid #454769; border-radius: 15px; padding: 14px; }
QPushButton#QuickAction:hover { background: #2B2C4A; border-color: #9677D4; }
QPushButton#Ghost { background: transparent; border: 1px solid #383B57; color: #AEB1C9; }
QPushButton#Danger { background: #44202D; border: 1px solid #7D445B; color: #FFC3D1; }

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background: #151928;
    color: #E8EAF5;
    border: 1px solid #3B405E;
    border-radius: 11px;
    padding: 8px 10px;
    selection-background-color: #7040A5;
    selection-color: #FFFFFF;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border: 1px solid #8A65C9;
}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {
    background: #22263B;
    border: 0;
    width: 18px;
}
QTextEdit#ChatInput { background: transparent; border: 0; padding: 8px 10px; font-size: 14px; }
QTextBrowser { background: transparent; border: 0; color: #E8EAF5; }

QComboBox::drop-down { border: 0; width: 25px; background: transparent; }
QComboBox::down-arrow { width: 7px; height: 7px; border-right: 2px solid #B49AFF; border-bottom: 2px solid #B49AFF; margin-right: 7px; }
QComboBox::drop-down:hover { background: #25213A; border-top-right-radius: 9px; border-bottom-right-radius: 9px; }
QComboBox QAbstractItemView { background: #151928; color: #E8EAF5; border: 1px solid #4A4D70; selection-background-color: #513477; outline: 0; }

QMenu { background: #141826; color: #E8EAF5; border: 1px solid #424769; border-radius: 10px; padding: 6px; }
QMenu::item { background: transparent; padding: 7px 20px; border-radius: 6px; }
QMenu::item:selected { background: #3E285C; color: #FFFFFF; }
QMenu::separator { height: 1px; background: #2C304A; margin: 4px 8px; }

QScrollArea { border: 0; background: #0C1020; }
QScrollArea > QWidget > QWidget { background: #0C1020; }
QScrollBar:vertical { width: 8px; background: transparent; margin: 4px; }
QScrollBar::handle:vertical { background: #46465F; border-radius: 4px; min-height: 28px; }
QScrollBar::handle:vertical:hover { background: #6B6A94; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { height: 0px; }

QProgressBar { background: #1C2033; border: 1px solid #363C57; border-radius: 5px; height: 9px; text-align: center; }
QProgressBar::chunk { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6E44B8, stop:1 #4C9AFF); border-radius: 4px; }

QTabWidget::pane { border: 1px solid #363B59; border-radius: 12px; top: -1px; background: #0C1020; }
QTabBar::tab { background: #161929; padding: 10px 17px; margin-right: 4px; border-radius: 8px; color: #AEB1C9; }
QTabBar::tab:selected { background: #3B2A55; color: white; border: 1px solid #6E4B9E; }

QCheckBox { spacing: 9px; color: #C4C6D9; }
QCheckBox::indicator { width: 16px; height: 16px; border-radius: 4px; border: 1px solid #4A4F73; background: #151928; }
QCheckBox::indicator:checked { background: #7136B5; border-color: #A370DF; }

QStatusBar { background: #0A0D17; color: #9296AF; border-top: 1px solid #252A40; }
QMessageBox, QToolTip { background: #121524; color: #E8EAF5; border: 1px solid #45496B; }
QMessageBox QLabel { color: #E8EAF5; }
"""

MESSAGE_CSS = r"""
body { background-color: transparent; color: #E7E8F3; font-family: 'Segoe UI', sans-serif; font-size: 13.5px; line-height: 1.55; }
p { margin: 4px 0 8px 0; }
h1,h2,h3,h4 { color: #F4F0FF; margin-top: 12px; }
a { color: #9D8AF4; }
pre { background: #111525; border: 1px solid #333953; border-radius: 9px; padding: 10px; white-space: pre-wrap; }
code { background: #20243A; color: #B9D2FF; border-radius: 4px; padding: 1px 3px; }
pre code { background: transparent; padding: 0; }
blockquote { border-left: 3px solid #8662B5; margin-left: 4px; padding-left: 10px; color: #B6B7CC; }
table { border-collapse: collapse; }
th,td { border: 1px solid #3B4058; padding: 5px; }
"""
