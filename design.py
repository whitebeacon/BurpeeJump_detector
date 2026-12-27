"""Shared visual components for both desktop entry points."""
from PyQt5.QtCore import Qt, QSize, QPointF, QRectF, QTimer
from PyQt5.QtGui import (QPainter, QColor, QLinearGradient, QRadialGradient, QPainterPath,
                         QFont, QIcon, QPixmap, QPen, QPolygonF)
from PyQt5.QtWidgets import (QWidget, QPushButton, QButtonGroup, QFrame, QSizePolicy, QCheckBox, QComboBox,
                             QVBoxLayout, QHBoxLayout, QLabel)
from PyQt5.QtSvg import QSvgRenderer

from algorithm import STEPS, CUES


INK = "#132721"
SUB = "#65736F"
ACCENT = "#BEF653"
GREEN = "#217457"
MIST = "#F1F4F3"
STYLE = """
QWidget {font: 14px "Microsoft YaHei UI"; color:#132721;}
QMainWindow, QDialog {background:#F3F6F5;}
QFrame#card {border:1px solid #DFE6E2; background:white; border-radius:20px;}
QFrame#top {background:white; border-bottom:1px solid #dfe6e2;}
QLabel {background:transparent;}
QToolTip {color:white; background:#132721; padding:6px; border:none;}
QPushButton, QComboBox, QSpinBox {border-radius:10px; border:1px solid #DDE4DF;
    padding: 5px 13px; background:white; font-weight:600;}
QPushButton:hover, QSpinBox:focus, QComboBox:hover {background:#F1F6F0; border-color:#ADBDB2;}
QPushButton:pressed {background:#DDEBDE;}
QPushButton#main {background:#BEF653; border:0; color:#142816; font-size:16px; font-weight:bold; border-radius:13px;}
QPushButton#main:hover {background:#ACE738;}
QPushButton#main:pressed {background:#9AD12E;}
QPushButton#dark {background:#17342C; color:white; border:0; font-size:15px;}
QPushButton#dark:hover {background:#2D5247;}
QPushButton#quiet {background:transparent; border:none; color:#536861;}
QPushButton#quiet:hover {background:#E8EEE9;}
QPushButton#nav {background:transparent; border:none; border-radius:0; color:#60726A;
                  border-bottom:3px solid transparent; font-size:15px;}
QPushButton#nav:checked {color:#132721; border-color:#69B044;}
QPushButton#nav:hover {color:#287553;}
QFrame#strip {background:#F0F3F2; border-radius:12px;}
QPushButton#tab {border:1px solid transparent; background:transparent; color:#596C65; padding:2px 4px;}
QPushButton#tab:checked {background:white; color:#122B24; border:1px solid #D7E0D9; border-radius:9px;}
QPushButton#tab:hover {color:#1E7753;}
QPushButton#chip {padding:3px 6px; border-radius:9px; color:#60736B;}
QPushButton#chip:checked {color:#266240; background:#EBF8DE; border-color:#9BD376;}
QPushButton#step {border-radius:12px; border:1px solid transparent; background:transparent; padding:0; color:#63756E;}
QPushButton#step:checked {background:#EEFADE; border-color:#BAE698; color:#244B31;}
QPushButton#step:hover {background:#EFF4EC;}
QPushButton#glass {color:white; border:1px solid rgba(255,255,255,48); background:rgba(255,255,255,18); border-radius:10px;}
QPushButton#glass:hover {background:rgba(255,255,255,46);}
QPushButton#square {padding:0; border-radius:11px;}
QPushButton#danger {color:#AD403B; background:#FFF7F6; border-color:#F0D6CE;}
QPushButton#main:disabled, QPushButton:disabled {background:#E3E9E6; color:#899790; border:0;}
QSpinBox#goal {border:0; font: bold 40px "Segoe UI"; background:transparent; padding:0;}
QComboBox, QSpinBox {padding:6px 10px; font-weight:normal;}
QComboBox::drop-down {border:0; width:32px;}
QSpinBox::up-button, QSpinBox::down-button {border:0; width:24px;}
QComboBox QAbstractItemView {background:white; selection-background-color:#E0F4C9; selection-color:#132721;}
QCheckBox {spacing:7px; color:#466158;}
QProgressBar {border:0; border-radius:4px; background:#E9EFEB; height:8px;}
QProgressBar::chunk {border-radius:4px; background:#7FC74E;}
QTableWidget {background:white; border:0; outline:none; selection-background-color:#EDF8E3; selection-color:#17342C;}
QHeaderView::section {border:none; padding:10px 5px; background:#F2F5F4; color:#596F66;}
QTableWidget::item {border-bottom:1px solid #EDF1EE; padding:4px;}
QTableWidget::item:hover {background:#F1F8ED;}
QScrollBar:vertical {background:#F5F7F6; width:8px;}
QScrollBar::handle:vertical {background:#BDC9C3; border-radius:4px; min-height:24px;}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0;}
"""

PATHS = {
    "heart": "M20 13Q26 3 17 3Q14 3 12 6Q10 3 7 3Q-2 3 4 13L12 21Z M3 12H8L10 9L13 15L15 12H21",
    "video": "M3 5H21V19H3Z M9 9L15 12L9 15Z",
    "camera": "M3 6H8L10 3H14L16 6H21V20H3Z M16 13A4 4 0 1 1 8 13A4 4 0 1 1 16 13",
    "history": "M3 6V11H8 M4 10A9 9 0 1 1 5 18 M12 7V13L16 15",
    "pulse": "M2 12H6L10 3L14 21L18 12H22",
    "arrow": "M3 12H21M14 5L21 12L14 19",
    "back": "M21 12H3M10 5L3 12L10 19",
    "plus": "M4 12H20 M12 4V20",
    "minus": "M4 12H20",
    "pause": "M8 5V19M16 5V19",
    "play": "M6 4L20 12L6 20Z",
    "stop": "M5 5H19V19H5Z",
    "sound": "M3 9H7L12 5V19L7 15H3Z M16 9Q19 12 16 15 M19 6Q25 12 19 18",
    "mute": "M3 9H7L12 5V19L7 15H3Z M16 10L22 16M16 16L22 10",
    "export": "M12 2V15M7 10L12 15L17 10M3 15V21H21V15",
    "check": "M4 12L10 18L20 6",
    "target": "M21 12A9 9 0 1 1 12 3M17 12A5 5 0 1 1 12 7M12 12L21 3M17 3V7H21",
    "file": "M2 6H9L12 9H22L20 20H2ZM3 6V4H9L12 7H20V9",
    "retry": "M4 4V10H10M4 10A8.5 8.5 0 1 1 5 17",
    "adjust": "M3 6H7 M11 6H21 M3 17H13 M17 17H21 M7 4H11V8H7Z M13 15H17V19H13Z"
}


def icon(key, color=INK):
    img = QPixmap(72, 72)
    img.fill(Qt.transparent)
    p = QPainter(img)
    if key == "logo":
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor(INK))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(0, 0, 72, 72, 19, 19)
        p.setBrush(QColor(ACCENT))
        for x, y in [(10, 28), (30, 16)]:
            p.drawPolygon(QPolygonF([QPointF(x,55), QPointF(x+13,55),
                                     QPointF(x+28,y), QPointF(x+15,y)]))
    else:
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
               f'<path d="{PATHS[key]}" fill="none" stroke="{color}" stroke-width="1.9" '
               'stroke-linecap="round" stroke-linejoin="round"/></svg>')
        QSvgRenderer(svg.encode()).render(p)
    p.end()
    return QIcon(img)


def layout(parent=None, gap=12, margins=0, horizontal=False):
    box = (QHBoxLayout if horizontal else QVBoxLayout)(parent)
    box.setSpacing(gap)
    box.setContentsMargins(*((margins,)*4 if isinstance(margins, int) else margins))
    return box


def row(parent=None, gap=12, margins=0):
    return layout(parent, gap, margins, True)


def label(text="", size=14, color=INK, bold=False, face="Microsoft YaHei UI"):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setStyleSheet(f'font: {"bold" if bold else "normal"} {size}px "{face}"; color:{color};')
    return w


def button(text, key="", style="", height=40, slot=None):
    b = QPushButton(("  " if key and text else "") + text)
    b.setObjectName(style)
    if key:
        b.setIcon(icon(key, "white" if style in ("dark", "glass") else INK))
        b.setIconSize(QSize(18, 18))
    if slot:
        b.clicked.connect(slot)
    b.setCursor(Qt.PointingHandCursor)
    b.setFixedHeight(height)
    return b


def card(margin=24, gap=12):
    w = QFrame()
    w.setObjectName("card")
    return w, layout(w, gap, margin)


class Select(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(SUB), 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.translate(self.width()-21, self.height()/2)
        p.drawPolyline(QPolygonF([QPointF(-5, -2), QPointF(0, 3), QPointF(5, -2)]))
        p.end()


class Switch(QCheckBox):
    def __init__(self, text):
        super().__init__(text)
        self.setCursor(Qt.PointingHandCursor)

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 46, 24)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor(GREEN) if self.hasFocus() else Qt.NoPen)
        p.setBrush(QColor(GREEN if self.isChecked() else "#B7C5BE"))
        p.drawRoundedRect(1, 3, 32, 18, 9, 9)
        p.setBrush(QColor("white"))
        p.setPen(Qt.NoPen)
        p.drawEllipse(17 if self.isChecked() else 3, 5, 14, 14)
        p.setPen(QColor(SUB))
        p.drawText(41, 0, self.width()-41, 24, Qt.AlignVCenter, self.text())
        p.end()


class Tabs(QFrame):
    def __init__(self, items, index=0):
        super().__init__()
        self.setObjectName("strip")
        box = row(self, 2, 4)
        self.group = QButtonGroup(self)
        for i, (name, key) in enumerate(items):
            b = button(name, key, "tab", 36)
            b.setCheckable(True)
            self.group.addButton(b, i)
            box.addWidget(b, 1)
        self.group.button(index).setChecked(True)

    def index(self):
        return self.group.checkedId()


class Screen(QWidget):
    """Scale a camera image without allowing its natural size to resize the window."""
    def __init__(self):
        super().__init__()
        self.frame = None
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def display(self, frame):
        self.frame = frame
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        mask = QPainterPath()
        mask.addRoundedRect(QRectF(self.rect()), 16, 16)
        p.setClipPath(mask)
        p.fillRect(self.rect(), QColor("#11231F"))
        if self.frame is not None:
            size = self.frame.size().scaled(self.size(), Qt.KeepAspectRatio)
            rect = QRectF(0, 0, size.width(), size.height())
            rect.moveCenter(QRectF(self.rect()).center())
            p.drawImage(rect, self.frame)
        p.end()


# Shoulder, elbow, wrist, hip, knee, ankle, ear and toe in a side-view movement study.
POSES = (
    (0,   (3,80, 8,121, 5,158, 5,146, 3,198, 5,250, 0,51, -18,260)),
    (12,  (-34,140,-46,180,-48,221, 18,171,-19,206,4,250,-52,120,-17,260)),
    (22,  (-55,182,-62,218,-68,255, 9,180,-30,206,2,249,-80,166,-18,260)),
    (32,  (-73,170,-72,212,-68,255, -6,167,33,202,69,221,-99,153,52,235)),
    (41,  (-74,172,-73,213,-68,255, -9,195,48,216,109,233,-102,161,98,259)),
    (51,  (-84,224,-48,215,-68,255, -16,229,45,232,107,237,-112,221,97,259)),
    (60,  (-74,172,-73,213,-68,255, -9,195,48,216,109,233,-102,161,98,259)),
    (67,  (-73,170,-72,212,-68,255,-8,166,25,206,67,221,-99,154,52,235)),
    (74,  (-55,182,-62,218,-68,255, 9,180,-30,206,2,249,-80,166,-18,260)),
    (81,  (-25,125,-56,145,-82,114, 17,174,-20,207,4,249,-42,101,-16,260)),
    (89,  (-4,76,-38,54,-25,16, 3,137,3,191,5,241,-6,46,-13,257)),
    (94,  (0,67,-21,35,-18,0, 5,124,7,177,9,227,-3,40,-7,244)),
    (100, (3,80,8,121,5,158,5,146,3,198,5,250,0,51,-18,260))
)


def pose_at(t):
    for (a, v), (b, w) in zip(POSES, POSES[1:]):
        if a <= t <= b:
            u = (t-a)/(b-a)
            u = u*u*(3-2*u)
            xy = [i*(1-u)+j*u for i, j in zip(v, w)]
            return [QPointF(x, y) for x, y in zip(xy[::2], xy[1::2])]


def athlete(p, t):
    s, e, w, h, k, a, ear, toe = pose_at(t)

    def limb(i, j, r, end, color):
        d = j-i
        n = QPointF(-d.y(), d.x()) / max(1, (d.x()**2+d.y()**2)**.5)
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([i+n*r, j+n*end, j-n*end, i-n*r]))
        p.drawEllipse(i, r, r)
        p.drawEllipse(j, end, end)

    p.setPen(Qt.NoPen)
    far = QPointF(12, -3)
    limb(s, e+far, 9., 7., "#7A9791")
    limb(e+far, w+far, 7., 5., "#93AFA7")
    limb(h, k+far, 14., 10., "#72938C")
    limb(k+far, a+far, 10., 6., "#72938C")
    limb(a+far, toe+far, 7., 5., "#8FB24F")
    limb(h, k, 15., 10., "#E3EEE8")
    limb(k, a, 10., 5., "#F1F6F5")
    limb(h, .42*h+.58*k, 19., 17., "#407263")
    limb(.70*k+.30*a, a, 9., 6., "#AECAC2")
    limb(a, toe, 8., 5., ACCENT)
    limb(s, ear, 9., 8., "#9BBAAE")
    limb(h, s, 16., 21., ACCENT)
    normal = QPointF(s.y()-h.y(), h.x()-s.x())*.26
    for v in (.19, .35):
        center = (1-v)*h + v*s
        limb(center-normal, center+normal+(s-h)*.15, 2., 2., "#8ABE3A")
    limb(ear, ear+(ear-s)*.32, 13., 13., "#F1F6F5")
    limb(s, e, 10., 7., "#E5F0EB")
    limb(e, w, 7., 5., "#FFFFFF")
    limb(w, .80*w+.20*e, 6., 6., "#60956C")


class Guide(QWidget):
    def __init__(self):
        super().__init__()
        self.t = 89
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.tick)
        outer = layout(self, 0)
        self.stage = Stage(self)
        upper = layout(self.stage, 0, (24, 19, 24, 22))
        bar = row()
        bar.addWidget(label("动作示范", 17, "white", True))
        bar.addStretch()
        self.real = button("真人演示", "video", "glass", 34)
        bar.addWidget(self.real)
        self.toggle = button("", "pause", "glass", 34, self.play)
        self.toggle.setFixedWidth(38)
        self.toggle.setToolTip("播放 / 暂停")
        bar.addWidget(self.toggle)
        upper.addLayout(bar)
        upper.addStretch()
        self.cue = label("", 15, "white", True)
        upper.addWidget(self.cue, 0, Qt.AlignHCenter)
        outer.addWidget(self.stage, 1)
        bottom = row(None, 6, (14, 13, 14, 13))
        self.buttons = []
        for i, text in enumerate(STEPS):
            b = button(text, style="step", height=49, slot=lambda _, index=i: self.choose(index))
            b.setCheckable(True)
            bottom.addWidget(b, 1)
            self.buttons.append(b)
        outer.addLayout(bottom)
        self.playing = True
        self.current = None
        self.refresh()

    def choose(self, i):
        self.t = (22, 41, 74, 94)[i]
        self.play()
        self.refresh()

    def play(self):
        self.playing = not self.playing
        self.timer.start() if self.playing else self.timer.stop()
        self.toggle.setIcon(icon("pause" if self.playing else "play", "white"))

    def showEvent(self, event):
        if self.playing:
            self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()

    def tick(self):
        self.t = (self.t + .63) % 100
        self.refresh()

    def refresh(self):
        i = sum(self.t >= x for x in (27, 64, 79))
        for j, b in enumerate(self.buttons):
            b.setChecked(j == i)
        if i != self.current:
            self.cue.setText(CUES[i])
            self.current = i
        self.stage.update()


class Stage(QWidget):
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        mask = QPainterPath()
        mask.addRoundedRect(0, 0, w, h+24, 19, 19)
        p.setClipPath(mask)
        bg = QLinearGradient(0, 0, w, h)
        bg.setColorAt(0, QColor("#0F211F"))
        bg.setColorAt(1, QColor("#1C3F35"))
        p.fillRect(self.rect(), bg)
        x, y = w/2, h-71
        r = min(w*.33, (h-110)*.58)
        light = QRadialGradient(x, y-r*.72, r*1.62)
        light.setColorAt(0, QColor(140, 221, 104, 64))
        light.setColorAt(1, QColor(140, 221, 104, 0))
        p.fillRect(self.rect(), light)
        p.setPen(QColor(208, 242, 218, 35))
        for i in range(22, w, 21):
            for j in range(72, int(y)-12, 21):
                p.drawPoint(i, j)
        font = QFont("Arial")
        font.setWeight(QFont.Black)
        font.setItalic(True)
        font.setPixelSize(int(min(w*.182, h*.32)))
        word = QPainterPath()
        word.addText(0, 0, font, "BURPEE")
        p.translate(x-word.boundingRect().center().x(), h*.405-word.boundingRect().center().y())
        p.setPen(QPen(QColor(214, 253, 201, 42), 1.1))
        p.drawPath(word)
        p.resetTransform()
        p.setPen(QPen(QColor(191, 248, 170, 31), 1))
        p.drawEllipse(QPointF(x, y+1), r*1.26, 16.)
        p.setPen(QPen(QColor(191, 248, 170, 100), 1))
        p.drawEllipse(QPointF(x, y), r*1.03, 11.)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(4, 25, 17, 130))
        p.drawEllipse(QPointF(x, y-1), .64*r, 6.)
        p.translate(x, y)
        scale = min((h-135)/270, w/330)
        p.scale(scale, scale)
        p.translate(0, -264)
        athlete(p, self.parent().t)
        p.end()
