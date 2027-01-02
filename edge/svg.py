"""Draws the two logo files on a PDF page as shapes, so they stay sharp at any zoom. Reads
only what those files use: groups with translate and scale, paths, circles, fill, stroke."""

from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree

ASSETS = Path(__file__).resolve().parent / "assets"
_TOKEN = re.compile(r"[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "A": 7, "Z": 0}


def _arc(x1, y1, rx, ry, turn, large, sweep, x2, y2) -> list[tuple]:
    """An SVG arc as cubic curves (the SVG specification, F.6.5)."""
    if not rx or not ry or (x1, y1) == (x2, y2):
        return [(x1, y1, x2, y2, x2, y2)]
    phi = math.radians(turn)
    cos, sin = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    px, py = cos * dx + sin * dy, -sin * dx + cos * dy
    grow = max(1.0, math.sqrt((px / rx) ** 2 + (py / ry) ** 2))
    rx, ry = abs(rx) * grow, abs(ry) * grow
    top = (rx * ry) ** 2 - (rx * py) ** 2 - (ry * px) ** 2
    k = math.sqrt(max(0.0, top / ((rx * py) ** 2 + (ry * px) ** 2)))
    k = -k if bool(large) == bool(sweep) else k
    qx, qy = k * rx * py / ry, -k * ry * px / rx
    cx, cy = cos * qx - sin * qy + (x1 + x2) / 2, sin * qx + cos * qy + (y1 + y2) / 2
    start = math.atan2((py - qy) / ry, (px - qx) / rx)
    span = math.atan2((-py - qy) / ry, (-px - qx) / rx) - start
    if sweep and span < 0:
        span += 2 * math.pi
    elif not sweep and span > 0:
        span -= 2 * math.pi
    n = max(1, math.ceil(abs(span) / (math.pi / 2) - 1e-9))
    step = span / n
    t = 4 / 3 * math.tan(step / 4)

    def point(a, b):
        return cos * rx * a - sin * ry * b + cx, sin * rx * a + cos * ry * b + cy

    out = []
    for i in range(n):
        a, b = start + i * step, start + (i + 1) * step
        out.append((*point(math.cos(a) - t * math.sin(a), math.sin(a) + t * math.cos(a)),
                    *point(math.cos(b) + t * math.sin(b), math.sin(b) - t * math.cos(b)),
                    *point(math.cos(b), math.sin(b))))  # fmt: skip
    return out


@lru_cache(maxsize=64)
def steps(d: str) -> tuple:
    """A path's data as ("M"|"L"|"C"|"Z", numbers) with absolute points."""
    # An arc's two flags may be written without a space: "0 01-6 7".
    d = re.sub(r"([aA][^a-zA-Z]*)", lambda m: _flags(m[1]), d)
    tokens = _TOKEN.findall(d)
    out, i, cmd = [], 0, ""
    x = y = sx = sy = 0.0
    last = None  # the previous curve's second control point
    while i < len(tokens):
        if tokens[i].isalpha():
            cmd, i = tokens[i], i + 1
        kind, rel = cmd.upper(), cmd.islower()
        n = _ARGS[kind]
        v = [float(t) for t in tokens[i : i + n]]
        i += n
        ox, oy = (x, y) if rel else (0.0, 0.0)
        control = None
        if kind == "Z":
            out.append(("Z", ()))
            x, y = sx, sy
        elif kind in "HV":
            x, y = (ox + v[0], y) if kind == "H" else (x, oy + v[0])
            out.append(("L", (x, y)))
        elif kind in "ML":
            x, y = ox + v[0], oy + v[1]
            out.append((kind, (x, y)))
            if kind == "M":
                sx, sy, cmd = x, y, "l" if rel else "L"
        elif kind in "CS":
            p = [a + (ox if j % 2 == 0 else oy) for j, a in enumerate(v)]
            if kind == "S":
                p = [2 * x - last[0], 2 * y - last[1], *p] if last else [x, y, *p]
            out.append(("C", tuple(p)))
            control, (x, y) = (p[2], p[3]), p[4:]
        else:
            for curve in _arc(x, y, *v[:5], ox + v[5], oy + v[6]):
                out.append(("C", curve))
            x, y = ox + v[5], oy + v[6]
        last = control
    return tuple(out)


def _flags(arcs: str) -> str:
    number = r"[-+]?(?:\d+\.?\d*|\.\d+)"
    one = rf"({number}[\s,]*{number}[\s,]*{number})[\s,]*([01])[\s,]*([01])[\s,]*({number})"
    return re.sub(one, r"\1 \2 \3 \4", arcs)


def draw_path(canvas, d: str, fill: bool, stroke: bool) -> None:
    p = canvas.beginPath()
    for kind, v in steps(d):
        {"M": p.moveTo, "L": p.lineTo, "C": p.curveTo, "Z": p.close}[kind](*v)
    canvas.drawPath(p, stroke=int(stroke), fill=int(fill))


@lru_cache(maxsize=4)
def _tree(name: str):
    return ElementTree.parse(ASSETS / name).getroot()


def size(name: str, height: float) -> float:
    """The logo's width at this height."""
    _, _, w, h = (float(v) for v in _tree(name).get("viewBox").split())
    return w * height / h


def draw(canvas, name: str, x: float, y: float, height: float) -> None:
    """The logo with its lower left corner at (x, y)."""
    root = _tree(name)
    left, top, _, h = (float(v) for v in root.get("viewBox").split())
    styles = dict(re.findall(r"\.([\w-]+)\{fill:(#\w+);?\}", ElementTree.tostring(root, "unicode")))
    canvas.saveState()
    canvas.translate(x, y + height)
    canvas.scale(height / h, -height / h)
    canvas.translate(-left, -top)
    _node(canvas, root, {"fill": "#000000", "stroke": "none", "width": 1.0}, styles)
    canvas.restoreState()


def _node(canvas, node, look: dict, styles: dict) -> None:
    look = {
        "fill": styles.get(node.get("class"), node.get("fill", look["fill"])),
        "stroke": node.get("stroke", look["stroke"]),
        "width": float(node.get("stroke-width", look["width"])),
    }
    canvas.saveState()
    for name, args in re.findall(r"(translate|scale)\(([^)]*)\)", node.get("transform", "")):
        v = [float(a) for a in re.split(r"[\s,]+", args.strip())]
        getattr(canvas, name)(v[0], v[1] if len(v) > 1 else v[0] if name == "scale" else 0)
    fill, stroke = look["fill"] != "none", look["stroke"] != "none"
    if fill:
        canvas.setFillColor(look["fill"])
    if stroke:
        canvas.setStrokeColor(look["stroke"])
        canvas.setLineWidth(look["width"])
    tag = node.tag.rsplit("}", 1)[-1]
    if tag == "path":
        draw_path(canvas, node.get("d"), fill, stroke)
    elif tag == "circle":
        canvas.circle(*(float(node.get(k)) for k in ("cx", "cy", "r")), stroke=stroke, fill=fill)
    for child in node:
        _node(canvas, child, look, styles)
    canvas.restoreState()
