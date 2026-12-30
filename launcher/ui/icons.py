from __future__ import annotations

import math
from pathlib import Path
from typing import Callable, Dict, Optional

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (QBrush, QColor, QIcon, QPainter, QPainterPath, QPen,
                           QPixmap, QPolygonF)

from .. import paths

Painter = Callable[[QPainter, float], None]
ELY_LOGO_FILENAMES = ("elyby_logo.png", "elyby_logo.webp", "elyby_logo.jpg",
                      "elyby_logo.jpeg")


def _pen(p: QPainter, color: str, w: float) -> None:
    pen = QPen(QColor(color))
    pen.setWidthF(w)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)


def _poly(p: QPainter, pts, close=True, color=None, w=1.8):
    poly = QPolygonF([QPointF(x, y) for x, y in pts])
    if close:
        fill = color or p.pen().color().name()
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(fill)))
        p.drawPolygon(poly)
    else:
        _pen(p, p.pen().color().name(), w)
        p.drawPolyline(poly)


def i_home(p: QPainter, s: float) -> None:
    _pen(p, p.pen().color().name(), s * 0.08)
    p.drawLine(QPointF(s * .18, s * .45), QPointF(s * .5, s * .18))
    p.drawLine(QPointF(s * .5, s * .18), QPointF(s * .82, s * .45))
    path = QPainterPath()
    path.moveTo(s * .12, s * .48)
    path.lineTo(s * .5, s * .16)
    path.lineTo(s * .88, s * .48)
    path.lineTo(s * .88, s * .84)
    path.lineTo(s * .12, s * .84)
    path.closeSubpath()
    p.drawPath(path)
    p.drawLine(QPointF(s * .42, s * .84), QPointF(s * .42, s * .6))
    p.drawLine(QPointF(s * .42, s * .6), QPointF(s * .58, s * .6))
    p.drawLine(QPointF(s * .58, s * .6), QPointF(s * .58, s * .84))


def i_cube(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    top = [(s * .5, s * .14), (s * .86, s * .33), (s * .5, s * .52), (s * .14, s * .33)]
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in top]))
    p.drawLine(QPointF(s * .14, s * .33), QPointF(s * .14, s * .7))
    p.drawLine(QPointF(s * .14, s * .7), QPointF(s * .5, s * .88))
    p.drawLine(QPointF(s * .5, s * .88), QPointF(s * .86, s * .7))
    p.drawLine(QPointF(s * .86, s * .7), QPointF(s * .86, s * .33))
    p.drawLine(QPointF(s * .5, s * .52), QPointF(s * .5, s * .88))


def i_package(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    p.drawRoundedRect(QRectF(s * .16, s * .26, s * .68, s * .56), s * .08, s * .08)
    p.drawLine(QPointF(s * .16, s * .42), QPointF(s * .84, s * .42))
    p.drawLine(QPointF(s * .5, s * .26), QPointF(s * .5, s * .42))
    p.drawLine(QPointF(s * .5, s * .26), QPointF(s * .84, s * .42))


def i_puzzle(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    path = QPainterPath()
    path.moveTo(s * .165, s * .29)
    path.lineTo(s * .285, s * .29)
    path.cubicTo(s * .255, s * .18, s * .30, s * .10, s * .405, s * .10)
    path.cubicTo(s * .51, s * .10, s * .555, s * .18, s * .525, s * .29)
    path.lineTo(s * .645, s * .29)
    path.quadTo(s * .69, s * .29, s * .69, s * .335)
    path.lineTo(s * .69, s * .465)
    path.cubicTo(s * .805, s * .44, s * .90, s * .475, s * .90, s * .575)
    path.cubicTo(s * .90, s * .675, s * .805, s * .71, s * .69, s * .685)
    path.lineTo(s * .69, s * .815)
    path.quadTo(s * .69, s * .86, s * .645, s * .86)
    path.lineTo(s * .165, s * .86)
    path.quadTo(s * .12, s * .86, s * .12, s * .815)
    path.lineTo(s * .12, s * .335)
    path.quadTo(s * .12, s * .29, s * .165, s * .29)
    path.closeSubpath()
    p.drawPath(path)


def i_coffee(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    p.drawRoundedRect(QRectF(s * .18, s * .34, s * .46, s * .38), s * .06, s * .06)
    p.drawArc(QRectF(s * .58, s * .4, s * .3, s * .26), -70 * 16, 180 * 16)
    p.drawLine(QPointF(s * .12, s * .82), QPointF(s * .76, s * .82))
    p.drawLine(QPointF(s * .32, s * .24), QPointF(s * .3, s * .12))
    p.drawLine(QPointF(s * .5, s * .24), QPointF(s * .5, s * .1))


def i_gear(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    p.save()
    p.setBrush(Qt.NoBrush)
    path = QPainterPath()
    teeth = 8
    for i in range(teeth * 2):
        a0 = math.pi * i / teeth
        r_out = s * 0.38 if i % 2 == 0 else s * 0.31
        x = s * .5 + math.cos(a0) * r_out
        y = s * .5 + math.sin(a0) * r_out
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()
    _pen(p, c, s * 0.075)
    p.drawPath(path)
    p.drawEllipse(QPointF(s * .5, s * .5), s * .14, s * .14)
    p.restore()


def i_terminal(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    p.drawRoundedRect(QRectF(s * .14, s * .2, s * .72, s * .58), s * .1, s * .1)
    p.drawPolyline(QPolygonF([QPointF(s * .3, s * .4), QPointF(s * .44, s * .5),
                              QPointF(s * .3, s * .6)]))
    p.drawLine(QPointF(s * .52, s * .62), QPointF(s * .7, s * .62))


def i_play(p: QPainter, s: float) -> None:
    color = p.pen().color().name()
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor(color)))
    p.drawPolygon(QPolygonF([QPointF(s * .26, s * .16), QPointF(s * .84, s * .5),
                             QPointF(s * .26, s * .84), QPointF(s * .26, s * .64),
                             QPointF(s * .56, s * .5), QPointF(s * .26, s * .36)]))


def i_download(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.085)
    p.drawLine(QPointF(s * .5, s * .16), QPointF(s * .5, s * .62))
    p.drawPolyline(QPolygonF([QPointF(s * .3, s * .44), QPointF(s * .5, s * .64),
                              QPointF(s * .7, s * .44)]))
    p.drawPolyline(QPolygonF([QPointF(s * .2, s * .7), QPointF(s * .2, s * .84),
                              QPointF(s * .8, s * .84), QPointF(s * .8, s * .7)]))


def i_upload(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.085)
    p.drawLine(QPointF(s * .5, s * .66), QPointF(s * .5, s * .28))
    p.drawPolyline(QPolygonF([QPointF(s * .3, s * .46), QPointF(s * .5, s * .26),
                              QPointF(s * .7, s * .46)]))
    p.drawPolyline(QPolygonF([QPointF(s * .2, s * .7), QPointF(s * .2, s * .84),
                              QPointF(s * .8, s * .84), QPointF(s * .8, s * .7)]))


def i_folder(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    path = QPainterPath()
    path.moveTo(s * .14, s * .74)
    path.lineTo(s * .14, s * .3)
    path.lineTo(s * .42, s * .3)
    path.lineTo(s * .5, s * .4)
    path.lineTo(s * .86, s * .4)
    path.lineTo(s * .86, s * .74)
    path.closeSubpath()
    p.drawPath(path)


def i_plus(p: QPainter, s: float) -> None:
    _pen(p, p.pen().color().name(), s * 0.09)
    p.drawLine(QPointF(s * .5, s * .22), QPointF(s * .5, s * .78))
    p.drawLine(QPointF(s * .22, s * .5), QPointF(s * .78, s * .5))


def i_trash(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    p.drawLine(QPointF(s * .18, s * .28), QPointF(s * .82, s * .28))
    p.drawLine(QPointF(s * .4, s * .28), QPointF(s * .4, s * .18))
    p.drawLine(QPointF(s * .4, s * .18), QPointF(s * .6, s * .18))
    p.drawLine(QPointF(s * .6, s * .18), QPointF(s * .6, s * .28))
    p.drawRoundedRect(QRectF(s * .24, s * .28, s * .52, s * .56), s * .05, s * .05)
    p.drawLine(QPointF(s * .42, s * .42), QPointF(s * .42, s * .7))
    p.drawLine(QPointF(s * .58, s * .42), QPointF(s * .58, s * .7))


def i_search(p: QPainter, s: float) -> None:
    _pen(p, p.pen().color().name(), s * 0.085)
    p.drawEllipse(QPointF(s * .44, s * .44), s * .26, s * .26)
    p.drawLine(QPointF(s * .63, s * .63), QPointF(s * .84, s * .84))


def i_refresh(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.08)
    rect = QRectF(s * .2, s * .2, s * .6, s * .6)
    p.drawArc(rect, 60 * 16, 250 * 16)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor(c)))
    p.drawPolygon(QPolygonF([QPointF(s * .74, s * .1), QPointF(s * .84, s * .34),
                             QPointF(s * .6, s * .3)]))


def i_check(p: QPainter, s: float) -> None:
    _pen(p, p.pen().color().name(), s * 0.1)
    p.drawPolyline(QPolygonF([QPointF(s * .22, s * .52), QPointF(s * .42, s * .72),
                              QPointF(s * .8, s * .28)]))


def i_close(p: QPainter, s: float) -> None:
    _pen(p, p.pen().color().name(), s * 0.09)
    p.drawLine(QPointF(s * .26, s * .26), QPointF(s * .74, s * .74))
    p.drawLine(QPointF(s * .74, s * .26), QPointF(s * .26, s * .74))


def i_user(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    p.drawEllipse(QPointF(s * .5, s * .335), s * .155, s * .155)
    p.drawArc(QRectF(s * .19, s * .61, s * .62, s * .44), 0, 180 * 16)


def i_globe(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    p.drawEllipse(QPointF(s * .5, s * .5), s * .34, s * .34)
    p.drawLine(QPointF(s * .16, s * .5), QPointF(s * .84, s * .5))
    p.drawArc(QRectF(s * .3, s * .16, s * .4, s * .68), 90 * 16, 180 * 16)
    p.drawArc(QRectF(s * .3, s * .16, s * .4, s * .68), 270 * 16, 180 * 16)


def i_edit(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    p.drawPolyline(QPolygonF([QPointF(s * .66, s * .16), QPointF(s * .84, s * .34),
                              QPointF(s * .38, s * .8), QPointF(s * .2, s * .86),
                              QPointF(s * .26, s * .68), QPointF(s * .66, s * .16)]))


def i_copy(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    p.drawRoundedRect(QRectF(s * .16, s * .16, s * .46, s * .54), s * .07, s * .07)
    p.drawRoundedRect(QRectF(s * .38, s * .3, s * .46, s * .54), s * .07, s * .07)


def i_external(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.08)
    p.drawPolyline(QPolygonF([QPointF(s * .62, s * .18), QPointF(s * .84, s * .18),
                              QPointF(s * .84, s * .4)]))
    p.drawLine(QPointF(s * .84, s * .18), QPointF(s * .48, s * .54))
    p.drawPolyline(QPolygonF([QPointF(s * .68, s * .82), QPointF(s * .2, s * .82),
                              QPointF(s * .2, s * .34), QPointF(s * .6, s * .34)]))


def i_cpu(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    p.drawRoundedRect(QRectF(s * .26, s * .26, s * .48, s * .48), s * .07, s * .07)
    p.drawRoundedRect(QRectF(s * .4, s * .4, s * .2, s * .2), s * .03, s * .03)
    for i in (0.36, 0.5, 0.64):
        p.drawLine(QPointF(s * i, s * .14), QPointF(s * i, s * .26))
        p.drawLine(QPointF(s * i, s * .74), QPointF(s * i, s * .86))
        p.drawLine(QPointF(s * .14, s * i), QPointF(s * .26, s * i))
        p.drawLine(QPointF(s * .74, s * i), QPointF(s * .86, s * i))


def i_palette(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.072)
    path = QPainterPath()
    path.moveTo(s * .50, s * .12)
    path.cubicTo(s * .75, s * .12, s * .91, s * .28, s * .91, s * .47)
    path.cubicTo(s * .91, s * .57, s * .84, s * .64, s * .75, s * .64)
    path.lineTo(s * .66, s * .64)
    path.cubicTo(s * .58, s * .64, s * .54, s * .71, s * .58, s * .78)
    path.cubicTo(s * .61, s * .83, s * .58, s * .88, s * .51, s * .88)
    path.cubicTo(s * .29, s * .88, s * .11, s * .72, s * .10, s * .50)
    path.cubicTo(s * .09, s * .29, s * .27, s * .12, s * .50, s * .12)
    path.closeSubpath()
    p.drawPath(path)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor(c)))
    for cx, cy, r in ((.31, .51, .060), (.38, .31, .060),
                      (.57, .27, .060), (.73, .43, .060)):
        p.drawEllipse(QPointF(s * cx, s * cy), s * r, s * r)
    p.setBrush(Qt.NoBrush)


def i_grass(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.07)
    p.drawRoundedRect(QRectF(s * .2, s * .3, s * .6, s * .54), s * .06, s * .06)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor(c)))
    p.drawRect(QRectF(s * .2, s * .3, s * .6, s * .16))
    p.setBrush(Qt.NoBrush)


def i_hammer(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.09)
    p.drawLine(QPointF(s * .3, s * .86), QPointF(s * .68, s * .34))
    p.drawRoundedRect(QRectF(s * .52, s * .14, s * .34, s * .26), s * .05, s * .05)


def i_anvil(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    path = QPainterPath()
    path.moveTo(s * .10, s * .35)
    path.cubicTo(s * .16, s * .28, s * .22, s * .25, s * .32, s * .25)
    path.lineTo(s * .84, s * .25)
    path.lineTo(s * .84, s * .42)
    path.lineTo(s * .66, s * .42)
    path.cubicTo(s * .66, s * .52, s * .69, s * .57, s * .78, s * .65)
    path.lineTo(s * .86, s * .77)
    path.lineTo(s * .86, s * .85)
    path.lineTo(s * .14, s * .85)
    path.lineTo(s * .14, s * .77)
    path.lineTo(s * .22, s * .65)
    path.cubicTo(s * .31, s * .57, s * .34, s * .52, s * .34, s * .42)
    path.lineTo(s * .24, s * .42)
    path.cubicTo(s * .18, s * .42, s * .13, s * .39, s * .10, s * .35)
    path.closeSubpath()
    p.drawPath(path)


def i_scroll(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    p.drawRoundedRect(QRectF(s * .16, s * .15, s * .68, s * .15), s * .075, s * .075)
    p.drawRoundedRect(QRectF(s * .16, s * .70, s * .68, s * .15), s * .075, s * .075)
    p.drawLine(QPointF(s * .23, s * .30), QPointF(s * .23, s * .70))
    p.drawLine(QPointF(s * .77, s * .30), QPointF(s * .77, s * .70))
    p.drawLine(QPointF(s * .39, s * .43), QPointF(s * .65, s * .43))
    p.drawLine(QPointF(s * .39, s * .56), QPointF(s * .57, s * .56))


def i_fox(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    path = QPainterPath()
    path.moveTo(s * .50, s * .89)
    path.lineTo(s * .22, s * .64)
    path.lineTo(s * .11, s * .46)
    path.lineTo(s * .14, s * .13)
    path.lineTo(s * .36, s * .31)
    path.lineTo(s * .50, s * .38)
    path.lineTo(s * .64, s * .31)
    path.lineTo(s * .86, s * .13)
    path.lineTo(s * .89, s * .46)
    path.lineTo(s * .78, s * .64)
    path.closeSubpath()
    p.drawPath(path)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor(c)))
    for ex in (0.35, 0.65):
        p.drawEllipse(QPointF(s * ex, s * .56), s * .042, s * .042)
    p.drawPolygon(QPolygonF([QPointF(s * .44, s * .71), QPointF(s * .56, s * .71),
                             QPointF(s * .50, s * .80)]))
    p.setBrush(Qt.NoBrush)


def i_layers(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.07)
    for dy in (0.0, 0.16, 0.32):
        p.drawPolygon(QPolygonF([QPointF(s * .5, s * (.22 + dy)),
                                 QPointF(s * .82, s * (.4 + dy)),
                                 QPointF(s * .5, s * (.58 + dy)),
                                 QPointF(s * .18, s * (.4 + dy))]))


def i_alert(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.08)
    p.drawLine(QPointF(s * .5, s * .18), QPointF(s * .5, s * .56))
    p.drawEllipse(QPointF(s * .5, s * .74), s * .045, s * .045)
    p.drawEllipse(QPointF(s * .5, s * .5), s * .38, s * .38)


def i_info(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.08)
    p.drawEllipse(QPointF(s * .5, s * .5), s * .36, s * .36)
    p.drawLine(QPointF(s * .5, s * .46), QPointF(s * .5, s * .72))
    p.drawEllipse(QPointF(s * .5, s * .3), s * .05, s * .05)


def i_chevron_left(p: QPainter, s: float) -> None:
    _pen(p, p.pen().color().name(), s * 0.09)
    p.drawPolyline(QPolygonF([QPointF(s * .62, s * .22), QPointF(s * .38, s * .5),
                              QPointF(s * .62, s * .78)]))


def i_chevron_right(p: QPainter, s: float) -> None:
    _pen(p, p.pen().color().name(), s * 0.09)
    p.drawPolyline(QPolygonF([QPointF(s * .38, s * .22), QPointF(s * .62, s * .5),
                              QPointF(s * .38, s * .78)]))


def i_sun(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.07)
    p.drawEllipse(QPointF(s * .5, s * .5), s * .19, s * .19)
    for i in range(8):
        a = math.pi * i / 4
        p.drawLine(QPointF(s * .5 + math.cos(a) * s * .28, s * .5 + math.sin(a) * s * .28),
                   QPointF(s * .5 + math.cos(a) * s * .38, s * .5 + math.sin(a) * s * .38))


def i_link(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.08)
    p.drawArc(QRectF(s * .12, s * .34, s * .44, s * .32), 90 * 16, 180 * 16)
    p.drawArc(QRectF(s * .44, s * .34, s * .44, s * .32), 270 * 16, 180 * 16)
    p.drawLine(QPointF(s * .36, s * .5), QPointF(s * .64, s * .5))


def i_grass_block(p: QPainter, s: float) -> None:
    i_grass(p, s)


def i_shield(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    path = QPainterPath()
    path.moveTo(s * .5, s * .12)
    path.lineTo(s * .82, s * .24)
    path.lineTo(s * .82, s * .5)
    path.cubicTo(s * .82, s * .72, s * .68, s * .84, s * .5, s * .9)
    path.cubicTo(s * .32, s * .84, s * .18, s * .72, s * .18, s * .5)
    path.lineTo(s * .18, s * .24)
    path.closeSubpath()
    p.drawPath(path)


def i_library(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    p.drawLine(QPointF(s * .12, s * .84), QPointF(s * .88, s * .84))
    p.drawRoundedRect(QRectF(s * .17, s * .28, s * .17, s * .48), s * .025, s * .025)
    p.drawRoundedRect(QRectF(s * .38, s * .16, s * .20, s * .60), s * .025, s * .025)
    p.drawRoundedRect(QRectF(s * .63, s * .26, s * .18, s * .50), s * .025, s * .025)
    p.drawLine(QPointF(s * .255, s * .4), QPointF(s * .255, s * .54))
    p.drawLine(QPointF(s * .72, s * .38), QPointF(s * .72, s * .52))


def i_book(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.07)
    p.drawPolyline(QPolygonF([QPointF(s * .5, s * .26), QPointF(s * .5, s * .84)]))
    p.drawPolyline(QPolygonF([QPointF(s * .5, s * .26), QPointF(s * .84, s * .2),
                              QPointF(s * .84, s * .74), QPointF(s * .5, s * .84)]))
    p.drawPolyline(QPolygonF([QPointF(s * .5, s * .26), QPointF(s * .16, s * .2),
                              QPointF(s * .16, s * .74), QPointF(s * .5, s * .84)]))
    _ = c


def i_sliders(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    p.drawLine(QPointF(s * .2, s * .32), QPointF(s * .8, s * .32))
    p.drawLine(QPointF(s * .2, s * .66), QPointF(s * .8, s * .66))
    p.setBrush(QBrush(QColor(c)))
    p.setPen(Qt.NoPen)
    p.drawEllipse(QPointF(s * .64, s * .32), s * .07, s * .07)
    p.drawEllipse(QPointF(s * .36, s * .66), s * .07, s * .07)


def i_keyboard(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    _pen(p, c, s * 0.075)
    p.drawRoundedRect(QRectF(s * .14, s * .32, s * .72, s * .40), s * .08, s * .08)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor(c)))
    for row in range(2):
        y = s * (.46 + row * .13)
        for col in range(4):
            p.drawRoundedRect(
                QRectF(s * (.24 + col * .14), y, s * .07, s * .06), s * .02, s * .02)
    p.drawRoundedRect(QRectF(s * .32, s * .62, s * .36, s * .055), s * .02, s * .02)


def i_heart(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    path = QPainterPath()
    path.moveTo(s * .5, s * .86)
    path.cubicTo(s * .10, s * .58, s * .14, s * .18, s * .36, s * .18)
    path.cubicTo(s * .45, s * .18, s * .5, s * .27, s * .5, s * .27)
    path.cubicTo(s * .5, s * .27, s * .55, s * .18, s * .64, s * .18)
    path.cubicTo(s * .86, s * .18, s * .90, s * .58, s * .5, s * .86)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor(c)))
    p.drawPath(path)


def i_verified(p: QPainter, s: float) -> None:
    c = p.pen().color().name()
    p.save()
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(QColor(c)))
    p.drawEllipse(QRectF(s * .06, s * .06, s * .88, s * .88))
    pen = QPen(QColor("#ffffff"))
    pen.setWidthF(s * 0.11)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawPolyline(QPolygonF([QPointF(s * .27, s * .52),
                              QPointF(s * .43, s * .68),
                              QPointF(s * .74, s * .34)]))
    p.restore()


ICONS: Dict[str, Painter] = {
    "home": i_home,
    "cube": i_cube,
    "package": i_package,
    "library": i_library,
    "puzzle": i_puzzle,
    "coffee": i_coffee,
    "gear": i_gear,
    "terminal": i_terminal,
    "play": i_play,
    "download": i_download,
    "upload": i_upload,
    "folder": i_folder,
    "plus": i_plus,
    "trash": i_trash,
    "search": i_search,
    "refresh": i_refresh,
    "check": i_check,
    "close": i_close,
    "user": i_user,
    "globe": i_globe,
    "edit": i_edit,
    "copy": i_copy,
    "external": i_external,
    "cpu": i_cpu,
    "palette": i_palette,
    "grass": i_grass,
    "hammer": i_hammer,
    "anvil": i_anvil,
    "scroll": i_scroll,
    "fox": i_fox,
    "layers": i_layers,
    "alert": i_alert,
    "info": i_info,
    "chevron-left": i_chevron_left,
    "chevron-right": i_chevron_right,
    "sun": i_sun,
    "link": i_link,
    "shield": i_shield,
    "book": i_book,
    "sliders": i_sliders,
    "keyboard": i_keyboard,
    "block": i_grass_block,
    "heart": i_heart,
    "verified": i_verified,
}


def _ely_logo_candidates() -> list[Path]:
    result: list[Path] = []
    seen = set()
    for base in (paths.base_dir(), paths.resource_dir()):
        for folder in (base, base / "assets"):
            for name in ELY_LOGO_FILENAMES:
                p = folder / name
                if p in seen:
                    continue
                seen.add(p)
                if p.is_file() and p.stat().st_size > 0:
                    result.append(p)
    return result


def ely_logo_pixmap(size: int = 20, fallback_color: str = "#e6edf3") -> QPixmap:
    best: Optional[QPixmap] = None
    best_area = -1
    for path in _ely_logo_candidates():
        src = QPixmap(str(path))
        if src.isNull():
            continue
        area = src.width() * src.height()
        if area > best_area:
            best = src
            best_area = area
    if best is not None:
        dpr = 2
        scaled = best.scaled(size * dpr, size * dpr, Qt.KeepAspectRatio,
                             Qt.SmoothTransformation)
        scaled.setDevicePixelRatio(dpr)
        return scaled
    return make_pixmap("shield", fallback_color, size)


def ely_logo_icon(size: int = 16, fallback_color: str = "#e6edf3") -> QIcon:
    return QIcon(ely_logo_pixmap(size, fallback_color))


def make_icon(name: str, color: str = "#e6edf3", size: int = 20,
              ratio: float = 4.0) -> QIcon:
    fn = ICONS.get(name, i_info)
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    _pen(p, color, size * ratio / 100.0)
    fn(p, float(size))
    p.end()
    return QIcon(pm)


def make_pixmap(name: str, color: str = "#e6edf3", size: int = 20,
                ratio: float = 8.5) -> QPixmap:
    fn = ICONS.get(name, i_info)
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    _pen(p, color, size * ratio / 100.0)
    fn(p, float(size))
    p.end()
    return pm
