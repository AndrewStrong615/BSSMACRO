"""Draws bssmacro/gui/opening.bmp, what shows while the program loads:

    QT_QPA_PLATFORM=offscreen python packaging/opening_picture.py
"""

import sys
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bssmacro import opening  # noqa: E402
from bssmacro.gui import theme as T  # noqa: E402

app = QApplication([])
T.apply("dark")
wide, high = opening.SIZE
picture = QImage(wide, high, QImage.Format.Format_RGB888)
picture.fill(QColor(T.C.panel))
p = QPainter(picture)
p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
p.setPen(QColor(T.C.edge))
p.drawRect(0, 0, wide - 1, high - 1)
T.draw_logo(p, QRectF(wide / 2 - 34, 34, 68, 68))
for y, text, font, colour in ((118, "Honeywise Macro", T.font(24, 700, T.DISPLAY), T.C.text),
                              (160, "Opening. The first time takes a little longer.", T.font(13), T.C.muted)):
    p.setFont(font)
    p.setPen(QColor(colour))
    p.drawText(QRectF(0, y, wide, 34), Qt.AlignmentFlag.AlignCenter, text)
p.end()
to = ROOT / "bssmacro/gui" / opening.PICTURE
data = bytes(picture.constBits())
Image.frombytes("RGB", (wide, high), data, "raw", "RGB", picture.bytesPerLine()).quantize(
    256, dither=Image.Dither.NONE).save(to)
print(to, to.stat().st_size)
