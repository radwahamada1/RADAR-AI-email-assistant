"""Generates the RADAR logo suite as SVG source artwork (deterministic, reviewable).

    python3 brand/build_brand.py        # writes brand/logo/*.svg

Mark: the "Sweep R" (docs/BRAND.md §2). One geometric R whose parts are a radar:
- the stem is the radar's vertical axis,
- the bowl is a quarter-circle scope sector centred on the R's own junction (the radar origin),
- the leg is the beam continuing out of the origin,
- inside the bowl, a leading beam line (knocked out) with a signal-green afterglow trailing
  behind it: the sweep.
Knockouts are real transparency (SVG masks), so the mark works with or without its tile on any
background. 32 px and 16 px use hand-tuned two-tone artwork drawn on their own pixel grids.
"""

from __future__ import annotations

import math
from pathlib import Path

OUT = Path(__file__).resolve().parent / "logo"

INK = "#0B1B2B"
INK_DARK_BG = "#132A40"  # tile on dark UIs: lifts the tile edge off near-black backgrounds
LIGHT = "#E8EEF5"
SIGNAL = "#16C79A"
SIGNAL_ON_LIGHT = "#0F9F7B"  # darker green for tile-less use on white (contrast)
WORD_LIGHT_BG = "#0E1A26"
WORD_DARK_BG = "#E8EEF5"

# Geometry in a 128-unit box (artwork kept inside the 8..120 tile, centred optically).
CX, CY, R, W = 47.0, 64.0, 36.0, 14.0  # radar origin on the stem; bowl radius; stroke width
LEAD, TRAIL = -40.0, -90.0  # sweep: leading beam angle and where the afterglow fades out
LEG_DX, LEG_DY = 30.0, 29.0  # leg vector from the origin


def pt(deg: float, r: float, cx: float = CX, cy: float = CY) -> tuple[float, float]:
    a = math.radians(deg)
    return round(cx + r * math.cos(a), 2), round(cy + r * math.sin(a), 2)


def r_silhouette(fill: str) -> str:
    """Stem + quarter-circle bowl + leg, as one light shape."""
    top = CY - R
    return (
        f'<rect x="{CX - W / 2}" y="{top}" width="{W}" height="{R + LEG_DY}" '
        f'rx="{W / 2}" fill="{fill}"/>'
        f'<path d="M{CX - W / 2} {CY} V{top + W / 2} A{W / 2} {W / 2} 0 0 1 {CX} {top} '
        f'A{R} {R} 0 0 1 {CX + R} {CY} Z" fill="{fill}"/>'
        f'<line x1="{CX}" y1="{CY}" x2="{CX + LEG_DX}" y2="{CY + LEG_DY}" stroke="{fill}" '
        f'stroke-width="{W}" stroke-linecap="round"/>'
    )


def sweep(uid: str, color: str) -> tuple[str, str]:
    """Gradient definition and the afterglow wedge (trail → leading beam)."""
    lead, trail = pt(LEAD, R), pt(TRAIL, R)
    g1, g2 = pt(TRAIL, R * 0.75), pt(LEAD, R * 0.75)
    return (
        f'<linearGradient id="{uid}-sweep" gradientUnits="userSpaceOnUse" '
        f'x1="{g1[0]}" y1="{g1[1]}" x2="{g2[0]}" y2="{g2[1]}">'
        f'<stop offset="0" stop-color="{color}" stop-opacity="0"/>'
        f'<stop offset="1" stop-color="{color}"/></linearGradient>',
        f'<path d="M{CX} {CY} L{trail[0]} {trail[1]} A{R} {R} 0 0 1 {lead[0]} {lead[1]} Z" '
        f'fill="url(#{uid}-sweep)"/>',
    )


def knockout_mask(uid: str, *, beam_w: float, origin_r: float) -> str:
    lead = pt(LEAD, R + 2)
    return (
        f'<mask id="{uid}-ko" maskUnits="userSpaceOnUse" x="0" y="0" width="128" height="128">'
        f'<rect width="128" height="128" fill="#fff"/>'
        f'<line x1="{CX}" y1="{CY}" x2="{lead[0]}" y2="{lead[1]}" '
        f'stroke="#000" stroke-width="{beam_w}"/>'
        f'<circle cx="{CX}" cy="{CY}" r="{origin_r}" fill="#000"/></mask>'
    )


def mark_body(
    *,
    size: float = 128,
    tile: str | None = INK,
    glyph: str = LIGHT,
    signal: str | None = SIGNAL,
    uid: str = "m",
) -> str:
    beam_w, origin_r = 3.5, 4.5  # full-detail mark: 48 px and up
    grad, wedge = sweep(uid, signal) if signal else ("", "")
    parts = [f'<g transform="scale({size / 128:g})">']
    if tile:
        parts.append(f'<rect x="8" y="8" width="112" height="112" rx="28" fill="{tile}"/>')
    parts.append(f"<defs>{grad}{knockout_mask(uid, beam_w=beam_w, origin_r=origin_r)}</defs>")
    parts.append(f'<g mask="url(#{uid}-ko)">{r_silhouette(glyph)}{wedge}</g>')
    parts.append("</g>")
    return "".join(parts)


def _small_mark(n: int, *, sx: float, cy: float, r: float, w: float, leg: float, dot: float) -> str:
    """Hand-tuned small icon on an n-unit grid: full-bleed tile, whole-pixel strokes, solid
    two-tone bowl (gradients and thin knockouts blur at these sizes)."""
    import math as _m

    cx = sx + w / 2  # radar origin on the stem's centre line
    top = cy - r
    lead_x = round(cx + r * _m.cos(_m.radians(-40)), 2)
    lead_y = round(cy + r * _m.sin(_m.radians(-40)), 2)
    parts = [
        f'<rect width="{n}" height="{n}" rx="{n * 0.22:g}" fill="{INK}"/>',
        f'<rect x="{sx}" y="{top}" width="{w}" height="{r + leg}" rx="{w / 2}" fill="{LIGHT}"/>',
        f'<path d="M{sx} {cy} V{top + w / 2} A{w / 2} {w / 2} 0 0 1 {cx} {top} '
        f'A{r} {r} 0 0 1 {cx + r} {cy} Z" fill="{LIGHT}"/>',
        f'<path d="M{cx} {cy} L{cx} {top} A{r} {r} 0 0 1 {lead_x} {lead_y} Z" fill="{SIGNAL}"/>',
        f'<line x1="{cx}" y1="{cy}" x2="{cx + leg}" y2="{cy + leg}" stroke="{LIGHT}" '
        f'stroke-width="{w}" stroke-linecap="round"/>',
    ]
    if dot:
        parts.append(f'<circle cx="{cx}" cy="{cy}" r="{dot}" fill="{INK}"/>')
    return "".join(parts)


def mark_16() -> str:
    return _small_mark(16, sx=5, cy=8, r=5, w=2, leg=4.5, dot=0)


def mark_32() -> str:
    return _small_mark(32, sx=9, cy=15.5, r=10, w=4, leg=9, dot=0)


def wordmark(x: float, y: float, height: float, color: str, accent: str) -> str:
    """Geometric stroke wordmark "RADAR". The A's have no crossbar; a signal dot replaces it."""
    k = height / 40  # letters drawn on a 40-unit cap height
    w = 7.0
    glyphs = {
        "R": ("M0 40 V0 H14 A10 10 0 0 1 14 20 H0 M13 20 L24 40", 28),
        "A": ("M0 40 L13 0 L26 40", 30),
        "D": ("M0 40 V0 H8 A20 20 0 0 1 8 40 Z", 32),
    }
    parts = [
        f'<g transform="translate({x} {y}) scale({k:g})" fill="none" stroke="{color}" '
        f'stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round">'
    ]
    cursor = 0.0
    for ch in "RADAR":
        d, adv = glyphs[ch]
        parts.append(f'<path transform="translate({cursor} 0)" d="{d}"/>')
        if ch == "A":
            parts.append(
                f'<circle cx="{cursor + 13}" cy="27" r="4" fill="{accent}" stroke="none"/>'
            )
        cursor += adv + 10
    parts.append("</g>")
    return "".join(parts)


WORD_WIDTH_UNITS = 28 + 30 + 32 + 30 + 28 + 10 * 4  # advance widths + gaps (40-unit cap height)


def svg(width: float, height: float, body: str, label: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:g} {height:g}" '
        f'width="{width:g}" height="{height:g}" role="img" aria-label="{label}">{body}</svg>\n'
    )


def build() -> dict[str, str]:
    files: dict[str, str] = {}
    # Icon-only marks (tile)
    files["radar-mark.svg"] = svg(128, 128, mark_body(), "RADAR")
    files["radar-mark-dark-bg.svg"] = svg(128, 128, mark_body(tile=INK_DARK_BG), "RADAR")
    files["radar-mark-32.svg"] = svg(32, 32, mark_32(), "RADAR")
    files["radar-mark-16.svg"] = svg(16, 16, mark_16(), "RADAR")
    # Glyph only (no tile) for placing directly on light or dark surfaces
    files["radar-glyph-light-bg.svg"] = svg(
        128, 128, mark_body(tile=None, glyph=INK, signal=SIGNAL_ON_LIGHT, uid="gl"), "RADAR"
    )
    files["radar-glyph-dark-bg.svg"] = svg(
        128, 128, mark_body(tile=None, glyph=LIGHT, signal=SIGNAL, uid="gd"), "RADAR"
    )
    # Monochrome: silhouette + knockouts in currentColor (sweep omitted)
    files["radar-mark-mono.svg"] = svg(
        128, 128, mark_body(tile=None, glyph="currentColor", signal=None, uid="mo"), "RADAR"
    )

    def horizontal(tile: str, word: str, uid: str) -> str:
        cap = 34
        word_w = WORD_WIDTH_UNITS * cap / 40
        body = mark_body(size=96, tile=tile, uid=uid) + wordmark(112, 31, cap, word, SIGNAL)
        return svg(112 + word_w + 12, 96, body, "RADAR")

    files["radar-logo-horizontal-light-bg.svg"] = horizontal(INK, WORD_LIGHT_BG, "hl")
    files["radar-logo-horizontal-dark-bg.svg"] = horizontal(INK_DARK_BG, WORD_DARK_BG, "hd")

    def stacked(tile: str, word: str, uid: str) -> str:
        cap = 28
        word_w = WORD_WIDTH_UNITS * cap / 40
        width = max(128.0, word_w + 16)
        body = (
            f'<g transform="translate({(width - 128) / 2:g} 0)">{mark_body(tile=tile, uid=uid)}</g>'
            + wordmark((width - word_w) / 2, 140, cap, word, SIGNAL)
        )
        return svg(width, 180, body, "RADAR")

    files["radar-logo-stacked-light-bg.svg"] = stacked(INK, WORD_LIGHT_BG, "sl")
    files["radar-logo-stacked-dark-bg.svg"] = stacked(INK_DARK_BG, WORD_DARK_BG, "sd")

    cap = 34
    word_w = WORD_WIDTH_UNITS * cap / 40
    files["radar-logo-horizontal-mono.svg"] = svg(
        112 + word_w + 12,
        96,
        mark_body(size=96, tile=None, glyph="currentColor", signal=None, uid="hm")
        + wordmark(112, 31, cap, "currentColor", "currentColor"),
        "RADAR",
    )
    return files


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for stale in OUT.glob("*.svg"):
        stale.unlink()  # remove assets of the previous mark (e.g. radar-mark-small.svg)
    for name, content in build().items():
        (OUT / name).write_text(content, encoding="utf-8")
        print(f"brand/logo/{name}")
