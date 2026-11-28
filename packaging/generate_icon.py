"""Generator ikony aplikacji (app.ico oraz app.svg) przy użyciu PySide6."""

from __future__ import annotations

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPen

ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)

SVG_CONTENT = """<svg xmlns="http://www.w3.org/2000/svg"
  viewBox="0 0 256 256" width="256" height="256">
  <defs>
    <linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#1E3A8A"/>
      <stop offset="100%" stop-color="#0F766E"/>
    </linearGradient>
  </defs>
  <rect x="16" y="16" width="224" height="224" rx="48" fill="url(#bg)"/>
  <g stroke="#E2E8F0" stroke-width="14" stroke-linecap="round">
    <line x1="56" y1="108" x2="56" y2="148"/>
    <line x1="84" y1="80" x2="84" y2="176"/>
    <line x1="112" y1="96" x2="112" y2="160"/>
    <line x1="144" y1="96" x2="144" y2="160"/>
    <line x1="172" y1="76" x2="172" y2="180"/>
    <line x1="200" y1="108" x2="200" y2="148"/>
  </g>
  <line x1="128" y1="44" x2="128" y2="212"
    stroke="#FBBF24" stroke-width="10" stroke-linecap="round" stroke-dasharray="18 14"/>
</svg>
"""


def _render_icon_png(size: int) -> bytes:
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)

    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    scale = size / 256.0
    margin = 16.0 * scale
    rect = QRectF(margin, margin, size - 2 * margin, size - 2 * margin)
    radius = 48.0 * scale

    gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
    gradient.setColorAt(0.0, QColor("#1E3A8A"))
    gradient.setColorAt(1.0, QColor("#0F766E"))

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    painter.drawRoundedRect(rect, radius, radius)

    wave_pen = QPen(QColor("#F8FAFC"))
    wave_pen.setWidthF(max(1.5, 14.0 * scale))
    wave_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(wave_pen)

    bars = [
        (56.0, 108.0, 148.0),
        (84.0, 80.0, 176.0),
        (108.0, 98.0, 158.0),
        (148.0, 98.0, 158.0),
        (172.0, 76.0, 180.0),
        (200.0, 108.0, 148.0),
    ]
    for x, y1, y2 in bars:
        painter.drawLine(QPointF(x * scale, y1 * scale), QPointF(x * scale, y2 * scale))

    cut_pen = QPen(QColor("#FBBF24"))
    cut_pen.setWidthF(max(1.4, 10.0 * scale))
    cut_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    cut_pen.setDashPattern([1.8, 1.4])
    painter.setPen(cut_pen)
    painter.drawLine(QPointF(128.0 * scale, 46.0 * scale), QPointF(128.0 * scale, 210.0 * scale))

    painter.end()

    byte_array = QByteArray()
    buffer = QBuffer(byte_array)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    buffer.close()
    return bytes(byte_array.data())


def build_ico_bytes(png_by_size: list[tuple[int, bytes]]) -> bytes:
    header = struct.pack("<HHH", 0, 1, len(png_by_size))
    entries = bytearray()
    payloads = bytearray()
    offset = 6 + 16 * len(png_by_size)

    for size, png_data in png_by_size:
        w_byte = 0 if size >= 256 else size
        h_byte = 0 if size >= 256 else size
        entry = struct.pack(
            "<BBBBHHII",
            w_byte,
            h_byte,
            0,
            0,
            1,
            32,
            len(png_data),
            offset,
        )
        entries.extend(entry)
        payloads.extend(png_data)
        offset += len(png_data)

    return header + bytes(entries) + bytes(payloads)


def generate_icons(icons_dir: Path) -> tuple[Path, Path]:
    icons_dir.mkdir(parents=True, exist_ok=True)
    app = QGuiApplication.instance() or QGuiApplication([])
    _ = app

    rendered = [(size, _render_icon_png(size)) for size in ICON_SIZES]
    ico_path = icons_dir / "app.ico"
    svg_path = icons_dir / "app.svg"

    ico_path.write_bytes(build_ico_bytes(rendered))
    svg_path.write_text(SVG_CONTENT, encoding="utf-8")
    return ico_path, svg_path


if __name__ == "__main__":
    target = Path(__file__).resolve().parents[1] / "src" / "audio_splitter" / "resources" / "icons"
    ico, svg = generate_icons(target)
    print(f"Generated: {ico} ({ico.stat().st_size} B), {svg}")
