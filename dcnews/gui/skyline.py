# -*- coding: utf-8 -*-
"""侧栏插画。以祈年殿三重檐为主体，按逻辑坐标绘制。"""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget


def _ink(p, color, width=0.8, fill=None):
    p.setPen(QPen(QColor(color), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(QColor(fill) if fill else Qt.NoBrush)


def _hall(p):
    """殿身、三层屋顶及宝顶，原点位于中轴线。"""
    outline = "#CF9187"
    _ink(p, outline, 1, "#F9E8DF")
    p.drawRect(QRectF(-35, 85, 70, 23))
    for x in range(-30, 31, 10):
        _ink(p, outline, 0.7, "#FFFAF5")
        p.drawRect(QRectF(x - 3, 95, 6, 12))
        p.drawLine(x, 95, x, 107)
        p.drawLine(x - 3, 100, x + 3, 100)
    _ink(p, outline, 2)
    for x in range(-35, 36, 10):
        p.drawLine(x, 91, x, 107)

    # 由下至上叠放。正面瓦垄的间隔由中间向两侧逐渐收窄。
    for y, radius, rise, neck in ((87, 49, 16, 26), (69, 38, 15, 19), (52, 29, 23, 2)):
        _ink(p, outline, 0.8, "#F5D8CB")
        p.drawRect(QRectF(-radius * .76, y, radius * 1.52, 8))
        bays = int(radius * .76 / 4)
        for i in range(-bays, bays + 1):
            p.drawLine(i * 4, y + 3, i * 4, y + 7)
        cap = QPainterPath(QPointF(-radius + 2, y))
        cap.lineTo(-radius * .76, y + 4)
        cap.lineTo(radius * .76, y + 4)
        cap.lineTo(radius - 2, y)
        p.drawPath(cap)

        roof = QPainterPath(QPointF(-radius, y))
        roof.quadTo(-neck - 5, y - 4, -neck, y - rise)
        roof.lineTo(neck, y - rise)
        roof.quadTo(neck + 5, y - 4, radius, y)
        roof.quadTo(0, y + 5, -radius, y)
        _ink(p, outline, 1, "#FFF3E9")
        p.drawPath(roof)
        _ink(p, "#E8B5A6", 0.55)
        for ratio in (-.92, -.78, -.56, -.3, 0, .3, .56, .78, .92):
            rib = QPainterPath(QPointF(neck * ratio, y - rise + 1))
            rib.quadTo((neck + 4) * ratio, y - 5, radius * ratio, y - 2 * ratio**2)
            p.drawPath(rib)
        _ink(p, outline, 1.1)
        edge = QPainterPath(QPointF(-radius, y - 1))
        edge.quadTo(0, y + 3, radius, y - 1)
        p.drawPath(edge)

    _ink(p, "#DBA765", 1.3, "#E7B773")
    p.drawLine(0, 19, 0, 29)
    p.drawLine(-2, 29, 2, 29)
    p.drawEllipse(QPointF(0, 23), 2, 2)
    p.drawLine(-3, 28, 3, 28)

    # 三层环形台基和中央台阶。
    _ink(p, "#DBADA0", 0.7, "#FFFBF6")
    for y, radius in ((108, 44), (115, 55), (122, 66)):
        p.drawRect(QRectF(-radius, y, radius * 2, 7))
        for side in (-1, 1):
            p.drawLine(side * 10, y + 2, side * radius, y + 2)
            for x in range(11, radius, 5):
                p.drawLine(side * x, y - 1, side * x, y + 4)
        p.drawLine(-radius, y + 4, radius, y + 4)
        p.drawLine(-9, y + 2, 9, y + 2)
        p.drawLine(-9, y + 6, 9, y + 6)
    for side in (-1, 1):
        p.drawLine(side * 8, 108, side * 13, 129)


def _street(p, x, y, scale):
    """近处的胡同屋脊。"""
    p.save()
    p.translate(x, y)
    p.scale(scale, scale)
    _ink(p, "#DFAC9E", 0.9, "#FFF6EF")
    p.drawRect(QRectF(-30, 0, 60, 21))
    for i in range(-24, 25, 8):
        p.drawRect(QRectF(i - 2, 6, 4, 10))
    roof = QPainterPath(QPointF(-36, 0))
    roof.quadTo(-24, -4, -21, -13)
    roof.quadTo(0, -10, 21, -13)
    roof.quadTo(24, -4, 36, 0)
    roof.quadTo(0, 3, -36, 0)
    p.drawPath(roof)
    for i in range(-18, 19, 4):
        p.drawLine(QPointF(i, -10), QPointF(i * 1.5, -1))
    p.restore()


class Skyline(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.fillRect(self.rect(), Qt.white)
            scale = self.width() / 220
            p.translate(0, (self.height() - 160 * scale) / 2)
            p.scale(scale, scale)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#FBE5C5"))
            p.drawEllipse(QPointF(150, 49), 21, 21)

            _ink(p, "#DDAB95", 0.9)
            for x, y, r in ((52, 29, 4), (66, 23, 3), (68, 36, 2)):
                bird = QPainterPath(QPointF(x - r, y))
                bird.quadTo(x - 1, y, x, y + r / 2)
                bird.quadTo(x + 1, y - 1, x + r, y - 1)
                p.drawPath(bird)

            _ink(p, "#F1D9BB")
            for x, y in ((7, 51), (151, 65), (33, 74)):
                cloud = QPainterPath(QPointF(x, y))
                cloud.lineTo(x + 12, y)
                cloud.cubicTo(x + 14, y - 4, x + 16, y - 4, x + 19, y - 3)
                cloud.cubicTo(x + 23, y - 11, x + 30, y - 9, x + 32, y - 3)
                cloud.lineTo(x + 48, y - 3)
                p.drawPath(cloud)
                p.drawLine(x + 25, y + 1, x + 56, y + 1)

            # 远山及两侧树冠。
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#FBF0E9"))
            ridge = QPainterPath(QPointF(0, 77))
            ridge.cubicTo(47, 69, 59, 111, 105, 108)
            ridge.cubicTo(149, 109, 182, 68, 220, 73)
            ridge.lineTo(220, 146)
            ridge.lineTo(0, 146)
            p.drawPath(ridge)
            p.setBrush(QColor("#F6E1D7"))
            for x, y, r in ((1, 102, 17), (20, 104, 12), (39, 114, 16),
                            (57, 115, 8), (155, 113, 8), (173, 109, 14),
                            (190, 103, 16), (212, 98, 13), (221, 103, 10)):
                p.drawEllipse(QPointF(x, y), r, r)
                p.drawRect(QRectF(x - r, y, 2 * r, 138 - y))
            p.save()
            p.translate(103, 0)
            _hall(p)
            p.restore()
            _street(p, 8, 114, 1)
            _street(p, 206, 109, .84)
            _street(p, 40, 133, 1.12)
            _street(p, 187, 130, 1.21)
            fade = QLinearGradient(0, 114, 0, 154)
            fade.setColorAt(0, QColor(255, 255, 255, 0))
            fade.setColorAt(1, QColor("#FFFFFF"))
            p.fillRect(QRectF(0, 114, 220, 52), fade)
