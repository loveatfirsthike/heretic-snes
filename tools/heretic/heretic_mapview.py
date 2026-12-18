"""Top-down map renderer for split planning: sectors filled by colour (via the map's own BSP,
vectorised over a pixel grid), lines drawn on top, labelled markers (start, keys, exits, locks).

render(lumps, fill, path, marks=(), labels=None, scale=None)
  fill:   {sector: (r,g,b)}; others are drawn dark grey
  marks:  [(x, y, (r,g,b), 'text')]
"""
import struct

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def _bsp_sectors(l, X, Y):
    nodes = [struct.unpack_from('<hhhh8h2H', l['NODES'], i) for i in range(0, len(l['NODES']), 28)]
    ss = [struct.unpack_from('<HH', l['SSECTORS'], i) for i in range(0, len(l['SSECTORS']), 4)]
    ss_sec = []
    for cnt, first in ss:
        li, d = struct.unpack_from('<HH', l['SEGS'], first * 12 + 6)
        side = struct.unpack_from('<H', l['LINEDEFS'], li * 14 + 10 + 2 * d)[0]
        ss_sec.append(struct.unpack_from('<H', l['SIDEDEFS'], side * 30 + 28)[0])
    out = np.full(X.shape, -1, dtype=int)
    stack = [(len(nodes) - 1, np.arange(X.size))]
    xf, yf = X.ravel(), Y.ravel()
    flat = out.ravel()
    while stack:
        n, idx = stack.pop()
        if idx.size == 0:
            continue
        if n & 0x8000:
            flat[idx] = ss_sec[n & 0x7FFF]
            continue
        nx, ny, dx, dy = nodes[n][:4]
        front = dx * (yf[idx] - ny) - dy * (xf[idx] - nx) <= 0
        stack.append((nodes[n][12], idx[front]))
        stack.append((nodes[n][13], idx[~front]))
    return out


def render(l, fill, path, marks=(), scale=None, title=None):
    verts = [struct.unpack_from('<hh', l['VERTEXES'], i) for i in range(0, len(l['VERTEXES']), 4)]
    lines = [struct.unpack_from('<HHHHHHH', l['LINEDEFS'], i) for i in range(0, len(l['LINEDEFS']), 14)]
    xs, ys = [v[0] for v in verts], [v[1] for v in verts]
    x0, x1, y0, y1 = min(xs) - 64, max(xs) + 64, min(ys) - 64, max(ys) + 64
    if scale is None:
        scale = min(1400 / (x1 - x0), 1400 / (y1 - y0))
    W, H = int((x1 - x0) * scale), int((y1 - y0) * scale)
    px = np.arange(W) / scale + x0
    py = y1 - np.arange(H) / scale
    X, Y = np.meshgrid(px, py)
    sec = _bsp_sectors(l, X, Y)
    # BSP gives every point a sector; keep only points really inside it (even-odd over its lines)
    sides = [struct.unpack_from('<H', l['SIDEDEFS'], i + 28)[0] for i in range(0, len(l['SIDEDEFS']), 30)]
    by_sec = {}
    for v1, v2, fl, sp, tg, s1, s2 in lines:
        for sd in (s1, s2):
            if sd != 0xFFFF:
                by_sec.setdefault(sides[sd], []).append((verts[v1], verts[v2]))
    flat = sec.ravel()
    xf, yf = X.ravel(), Y.ravel()
    order = np.argsort(flat, kind='stable')
    bounds = np.searchsorted(flat[order], np.arange(-1, len(l['SECTORS']) // 26 + 1))
    for s in range(len(l['SECTORS']) // 26):
        idx = order[bounds[s + 1]:bounds[s + 2]]
        if idx.size == 0:
            continue
        px_, py_ = xf[idx], yf[idx]
        odd = np.zeros(idx.size, dtype=bool)
        for (ax, ay), (bx, by) in by_sec.get(s, ()):
            if ay == by:
                continue
            cond = (ay > py_) != (by > py_)
            xi = ax + (py_ - ay) * (bx - ax) / (by - ay)
            odd ^= cond & (xi > px_)
        flat[idx[~odd]] = -1
    sec = flat.reshape(X.shape)    # outside the map: point's sector is not enclosed - keep BSP answer but darken via one-sided test later
    img = np.full((H, W, 3), 24, dtype=np.uint8)
    secs_n = len(l['SECTORS']) // 26
    base = np.array([fill.get(s, (70, 70, 70)) for s in range(secs_n)] + [(24, 24, 24)], dtype=np.uint8)
    img[:] = base[np.where(sec < 0, secs_n, sec)]
    im = Image.fromarray(img)
    dr = ImageDraw.Draw(im)

    def P(x, y):
        return ((x - x0) * scale, (y1 - y) * scale)
    for v1, v2, fl, sp, tg, s1, s2 in lines:
        col = (240, 240, 240) if s2 == 0xFFFF else (150, 150, 150)
        if sp:
            col = (255, 220, 0)
        dr.line([P(*verts[v1]), P(*verts[v2])], fill=col, width=2 if (s2 == 0xFFFF or sp) else 1)
    try:
        font = ImageFont.truetype('arial.ttf', 14)
    except OSError:
        font = ImageFont.load_default()
    for x, y, col, text in marks:
        cx, cy = P(x, y)
        dr.ellipse([cx - 6, cy - 6, cx + 6, cy + 6], fill=col, outline=(0, 0, 0))
        if text:
            dr.text((cx + 8, cy - 8), text, fill=col, font=font, stroke_width=2, stroke_fill=(0, 0, 0))
    if title:
        dr.text((10, 10), title, fill=(255, 255, 255), font=font, stroke_width=2, stroke_fill=(0, 0, 0))
    im.save(path)
    return im
