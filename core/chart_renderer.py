"""Railway-safe candlestick PNG renderer for AJ.

Uses Pillow when installed, otherwise a pure-Python PNG encoder so startup,
--demo, and tests never crash if the optional imaging library is missing.
"""

from __future__ import annotations

import base64
import struct
import zlib
from typing import Any

from core.features import bars_from_any, support_resistance, vwap_last

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _f(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _vwap_series(bars: list[dict[str, Any]]) -> list[float]:
    cum_pv = 0.0
    cum_vol = 0.0
    out: list[float] = []
    for bar in bars:
        typical = (_f(bar.get("high")) + _f(bar.get("low")) + _f(bar.get("close"))) / 3.0
        vol = max(_f(bar.get("volume")), 1.0)
        cum_pv += typical * vol
        cum_vol += vol
        out.append(cum_pv / cum_vol if cum_vol else typical)
    return out


class _Canvas:
    def __init__(self, width: int, height: int, color: tuple[int, int, int]) -> None:
        self.width = width
        self.height = height
        self.pixels = bytearray(width * height * 3)
        self.fill_rect(0, 0, width, height, color)

    def _idx(self, x: int, y: int) -> int:
        return (y * self.width + x) * 3

    def put(self, x: int, y: int, color: tuple[int, int, int]) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            i = self._idx(x, y)
            self.pixels[i : i + 3] = bytes(color)

    def fill_rect(self, x: int, y: int, w: int, h: int, color: tuple[int, int, int]) -> None:
        x0 = max(0, x)
        y0 = max(0, y)
        x1 = min(self.width, x + w)
        y1 = min(self.height, y + h)
        for yy in range(y0, y1):
            row = self._idx(x0, yy)
            for xx in range(x0, x1):
                i = row + (xx - x0) * 3
                self.pixels[i : i + 3] = bytes(color)

    def line(self, x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int]) -> None:
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        while True:
            self.put(x0, y0, color)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def hline(self, y: int, color: tuple[int, int, int], x0: int = 0, x1: int | None = None) -> None:
        x1 = self.width - 1 if x1 is None else x1
        for x in range(max(0, x0), min(self.width, x1 + 1)):
            self.put(x, y, color)


# Tiny 3x5 digit/letter glyphs for price labels in the fallback renderer.
_GLYPHS = {
    "0": ["111", "101", "101", "101", "111"],
    "1": ["010", "110", "010", "010", "111"],
    "2": ["111", "001", "111", "100", "111"],
    "3": ["111", "001", "111", "001", "111"],
    "4": ["101", "101", "111", "001", "001"],
    "5": ["111", "100", "111", "001", "111"],
    "6": ["111", "100", "111", "101", "111"],
    "7": ["111", "001", "001", "001", "001"],
    "8": ["111", "101", "111", "101", "111"],
    "9": ["111", "101", "111", "001", "111"],
    ".": ["000", "000", "000", "000", "010"],
    "-": ["000", "000", "111", "000", "000"],
    "S": ["111", "100", "111", "001", "111"],
    "R": ["110", "101", "110", "101", "101"],
    "V": ["101", "101", "101", "101", "010"],
    "W": ["101", "101", "101", "111", "101"],
    "A": ["010", "101", "111", "101", "101"],
    "P": ["110", "101", "110", "100", "100"],
    " ": ["000", "000", "000", "000", "000"],
}


def _draw_text(canvas: _Canvas, text: str, x: int, y: int, color: tuple[int, int, int]) -> None:
    cx = x
    for ch in text:
        glyph = _GLYPHS.get(ch, _GLYPHS[" "])
        for row_i, row in enumerate(glyph):
            for col_i, bit in enumerate(row):
                if bit == "1":
                    canvas.put(cx + col_i, y + row_i, color)
        cx += 4


def _encode_png(canvas: _Canvas) -> bytes:
    raw = bytearray()
    stride = canvas.width * 3
    for y in range(canvas.height):
        raw.append(0)
        start = y * stride
        raw.extend(canvas.pixels[start : start + stride])
    compressed = zlib.compress(bytes(raw), 9)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", canvas.width, canvas.height, 8, 2, 0, 0, 0)
    return PNG_MAGIC + chunk(b"IHDR", ihdr) + chunk(b"IDAT", compressed) + chunk(b"IEND", b"")


def _render_fallback(
    bars: list[dict[str, Any]],
    *,
    ticker: str,
    timeframe: str,
    width: int,
    height: int,
) -> bytes:
    canvas = _Canvas(width, height, (8, 12, 22))
    canvas.fill_rect(0, 0, width, 18, (16, 24, 42))
    if not bars:
        _draw_text(canvas, "NO BARS", 12, 28, (255, 191, 60))
        return _encode_png(canvas)

    pad_l, pad_r, pad_t, pad_b = 8, 56, 24, 10
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    highs = [_f(b.get("high")) for b in bars]
    lows = [_f(b.get("low")) for b in bars]
    support, resistance = support_resistance(bars)
    vwap = vwap_last(bars)
    min_p = min(lows + [support, vwap] if support else lows)
    max_p = max(highs + [resistance, vwap] if resistance else highs)
    span = max(max_p - min_p, 0.01)

    def y_of(price: float) -> int:
        return int(pad_t + (1.0 - (price - min_p) / span) * (plot_h - 1))

    # Support / resistance / VWAP
    if support:
        ys = y_of(support)
        canvas.hline(ys, (61, 240, 255), pad_l, pad_l + plot_w)
        _draw_text(canvas, f"S {support:.2f}", pad_l + plot_w + 2, max(pad_t, ys - 2), (61, 240, 255))
    if resistance:
        yr = y_of(resistance)
        canvas.hline(yr, (255, 79, 216), pad_l, pad_l + plot_w)
        _draw_text(canvas, f"R {resistance:.2f}", pad_l + plot_w + 2, max(pad_t, yr - 2), (255, 79, 216))
    series = _vwap_series(bars)
    step = plot_w / max(1, len(bars))
    for i in range(1, len(series)):
        x0 = int(pad_l + (i - 1) * step + step / 2)
        x1 = int(pad_l + i * step + step / 2)
        canvas.line(x0, y_of(series[i - 1]), x1, y_of(series[i]), (255, 191, 60))
    if series:
        _draw_text(canvas, f"VWAP {series[-1]:.2f}", pad_l + 2, 4, (255, 191, 60))

    body_w = max(2, int(step * 0.6))
    for i, bar in enumerate(bars):
        cx = int(pad_l + i * step + step / 2)
        o, h, l, c = _f(bar.get("open")), _f(bar.get("high")), _f(bar.get("low")), _f(bar.get("close"))
        color = (57, 255, 136) if c >= o else (255, 77, 109)
        canvas.line(cx, y_of(h), cx, y_of(l), color)
        top = min(y_of(o), y_of(c))
        bot = max(y_of(o), y_of(c))
        canvas.fill_rect(cx - body_w // 2, top, body_w, max(1, bot - top), color)
    _draw_text(canvas, f"{ticker} {timeframe}", 8, 4, (232, 238, 252))
    return _encode_png(canvas)


def _render_pillow(
    bars: list[dict[str, Any]],
    *,
    ticker: str,
    timeframe: str,
    width: int,
    height: int,
) -> bytes:
    from io import BytesIO

    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (width, height), (8, 12, 22))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.load_default()
    except Exception:
        font = None
    draw.rectangle((0, 0, width, 20), fill=(16, 24, 42))
    draw.text((8, 4), f"{ticker} {timeframe}  candles + VWAP + S/R", fill=(232, 238, 252), font=font)
    if not bars:
        draw.text((12, 36), "NO BARS", fill=(255, 191, 60), font=font)
        buf = BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    pad_l, pad_r, pad_t, pad_b = 10, 78, 28, 12
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    highs = [_f(b.get("high")) for b in bars]
    lows = [_f(b.get("low")) for b in bars]
    support, resistance = support_resistance(bars)
    series = _vwap_series(bars)
    min_p = min(lows + ([support] if support else []) + ([series[-1]] if series else []))
    max_p = max(highs + ([resistance] if resistance else []) + ([series[-1]] if series else []))
    span = max(max_p - min_p, 0.01)

    def y_of(price: float) -> float:
        return pad_t + (1.0 - (price - min_p) / span) * (plot_h - 1)

    if support:
        ys = y_of(support)
        draw.line((pad_l, ys, pad_l + plot_w, ys), fill=(61, 240, 255), width=1)
        draw.text((pad_l + plot_w + 4, ys - 6), f"S {support:.2f}", fill=(61, 240, 255), font=font)
    if resistance:
        yr = y_of(resistance)
        draw.line((pad_l, yr, pad_l + plot_w, yr), fill=(255, 79, 216), width=1)
        draw.text((pad_l + plot_w + 4, yr - 6), f"R {resistance:.2f}", fill=(255, 79, 216), font=font)
    step = plot_w / max(1, len(bars))
    if len(series) >= 2:
        pts = [(pad_l + i * step + step / 2, y_of(series[i])) for i in range(len(series))]
        draw.line(pts, fill=(255, 191, 60), width=2)
        draw.text((pad_l + 4, 22), f"VWAP {series[-1]:.2f}", fill=(255, 191, 60), font=font)
    body_w = max(3, int(step * 0.55))
    for i, bar in enumerate(bars):
        cx = pad_l + i * step + step / 2
        o, h, l, c = _f(bar.get("open")), _f(bar.get("high")), _f(bar.get("low")), _f(bar.get("close"))
        color = (57, 255, 136) if c >= o else (255, 77, 109)
        draw.line((cx, y_of(h), cx, y_of(l)), fill=color, width=1)
        top = min(y_of(o), y_of(c))
        bot = max(y_of(o), y_of(c))
        draw.rectangle((cx - body_w / 2, top, cx + body_w / 2, max(top + 1, bot)), fill=color)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def render_chart_png(
    bars: list[dict[str, Any]] | None,
    *,
    ticker: str = "NVDA",
    timeframe: str = "5m",
    width: int = 640,
    height: int = 360,
) -> bytes:
    """Render OHLC candles, VWAP, and labeled support/resistance as PNG bytes."""
    clean = bars_from_any(bars)[-60:]
    try:
        import PIL  # noqa: F401

        return _render_pillow(clean, ticker=ticker.upper(), timeframe=timeframe, width=width, height=height)
    except Exception:
        return _render_fallback(clean, ticker=ticker.upper(), timeframe=timeframe, width=width, height=height)


def png_to_base64(png: bytes) -> str:
    return base64.b64encode(png).decode("ascii")


def png_data_url(png: bytes) -> str:
    return "data:image/png;base64," + png_to_base64(png)


def is_png(data: bytes) -> bool:
    return bool(data) and data.startswith(PNG_MAGIC)
