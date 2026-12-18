"""Minimal Doom node builder (vanilla format) for edited / split Heretic maps.

RIPDOOM reads a level's own VERTEXES/SEGS/SSECTORS/NODES/BLOCKMAP/REJECT, so any geometry edit
needs them rebuilt. Splits are costed heavily: every split adds a vertex, and the Reality Engine
allows only 1056 vertexes per level (rle.i MaxRLVertexes).

build(lumps) takes a dict with THINGS, LINEDEFS, SIDEDEFS, VERTEXES, SECTORS and returns a new dict
with all ten map lumps. Unused vertexes are dropped and linedefs renumbered.
REJECT is all zero (everything may see everything): always correct, only slower sight checks.

CLI: py tools/heretic/nodebuild.py <lump dir>   (rewrites the lumps in place, e.g. a DOOMDATA level)
"""
import math
import os
import struct
import sys

import numpy as np

SPLIT_COST = 16          # one split costs as much as 16 segs of imbalance
MAX_CANDIDATES = 300     # partition lines evaluated per node (spread sample when more)
ON_EPS = 0.5             # distance (map units) treated as "on the partition line"


def _parse(lumps):
    verts = [struct.unpack_from('<hh', lumps['VERTEXES'], i) for i in range(0, len(lumps['VERTEXES']), 4)]
    lines = [list(struct.unpack_from('<HHHHHHH', lumps['LINEDEFS'], i)) for i in range(0, len(lumps['LINEDEFS']), 14)]
    sides = [struct.unpack_from('<H', lumps['SIDEDEFS'], i + 28)[0] for i in range(0, len(lumps['SIDEDEFS']), 30)]
    return verts, lines, sides


class Builder:
    def __init__(self, verts, lines, sides):
        used = sorted({v for l in lines for v in l[:2]})
        remap = {v: i for i, v in enumerate(used)}
        self.verts = [tuple(verts[v]) for v in used]
        self.vindex = {p: i for i, p in enumerate(self.verts)}
        self.lines = [[remap[l[0]], remap[l[1]]] + l[2:] for l in lines]
        self.sides = sides
        self.segs_out, self.ssectors, self.nodes = [], [], []

    def vertex(self, x, y):
        p = (int(round(x)), int(round(y)))
        if p not in self.vindex:
            self.vindex[p] = len(self.verts)
            self.verts.append(p)
        return self.vindex[p]

    def initial_segs(self):
        segs = []
        for li, l in enumerate(self.lines):
            v1, v2, s1, s2 = l[0], l[1], l[5], l[6]
            if self.verts[v1] == self.verts[v2]:
                continue
            a, b = self.verts[v1], self.verts[v2]
            # seg: [v1, v2, line, dir, sector, ax, ay, bx, by (partition = original line, seg direction)]
            segs.append([v1, v2, li, 0, self.sides[s1], a[0], a[1], b[0], b[1]])
            if s2 != 0xFFFF:
                segs.append([v2, v1, li, 1, self.sides[s2], b[0], b[1], a[0], a[1]])
        return segs

    # ---- classification ---------------------------------------------------
    def _sides(self, segs, part):
        x, y, dx, dy = part
        ln = math.hypot(dx, dy)
        P = np.array([[self.verts[s[0]][0], self.verts[s[0]][1], self.verts[s[1]][0], self.verts[s[1]][1]] for s in segs], float)
        ca = (dx * (P[:, 1] - y) - dy * (P[:, 0] - x)) / ln
        cb = (dx * (P[:, 3] - y) - dy * (P[:, 2] - x)) / ln
        fa = np.where(np.abs(ca) < ON_EPS, 0, np.where(ca < 0, 1, -1))      # +1 = front (right side)
        fb = np.where(np.abs(cb) < ON_EPS, 0, np.where(cb < 0, 1, -1))
        same = ((P[:, 2] - P[:, 0]) * dx + (P[:, 3] - P[:, 1]) * dy) > 0
        return fa, fb, same

    def _cost(self, segs, part):
        fa, fb, same = self._sides(segs, part)
        on = (fa == 0) & (fb == 0)
        split = (fa * fb) < 0
        front = (((fa >= 0) & (fb >= 0) & ~on) | (on & same)).sum()
        back = (((fa <= 0) & (fb <= 0) & ~on) | (on & ~same)).sum()
        ns = split.sum()
        front += ns
        back += ns
        if back == 0 or front == 0:
            return None
        return abs(int(front) - int(back)) + SPLIT_COST * int(ns)

    def convex(self, segs):
        for s in segs:
            fa, fb, same = self._sides(segs, (s[5], s[6], s[7] - s[5], s[8] - s[6]))
            on = (fa == 0) & (fb == 0)
            if ((fa < 0) | (fb < 0)).any() or (on & ~same).any():
                return False
        return True

    def split_segs(self, segs, part):
        x, y, dx, dy = part
        fa, fb, same = self._sides(segs, part)
        front, back = [], []
        for s, a, b, sm in zip(segs, fa, fb, same):
            if a == 0 and b == 0:
                (front if sm else back).append(s)
            elif a >= 0 and b >= 0:
                front.append(s)
            elif a <= 0 and b <= 0:
                back.append(s)
            else:
                (x1, y1), (x2, y2) = self.verts[s[0]], self.verts[s[1]]
                den = dy * (x2 - x1) - dx * (y2 - y1)
                t = (dx * (y1 - y) - dy * (x1 - x)) / den
                nv = self.vertex(x1 + t * (x2 - x1), y1 + t * (y2 - y1))
                if nv in (s[0], s[1]):          # rounded onto an endpoint: no split, side of the far end
                    far = b if nv == s[0] else a
                    (front if far > 0 else back).append(s)
                    continue
                s1 = s[:]; s1[1] = nv
                s2 = s[:]; s2[0] = nv
                (front if a > 0 else back).append(s1)
                (front if b > 0 else back).append(s2)
        return front, back

    # ---- recursion ---------------------------------------------------------
    def bbox(self, segs):
        xs = [self.verts[v][0] for s in segs for v in s[:2]]
        ys = [self.verts[v][1] for s in segs for v in s[:2]]
        return (max(ys), min(ys), min(xs), max(xs))       # top, bottom, left, right

    def subsector(self, segs):
        first = len(self.segs_out)
        self.segs_out += segs
        self.ssectors.append((len(segs), first))
        return 0x8000 | (len(self.ssectors) - 1)

    def build(self, segs):
        if self.convex(segs):
            return self.subsector(segs)
        cands, seen = [], set()
        for s in segs:
            key = (s[5], s[6], s[7], s[8])
            if key not in seen:
                seen.add(key)
                cands.append((s[5], s[6], s[7] - s[5], s[8] - s[6]))
        if len(cands) > MAX_CANDIDATES:
            step = len(cands) / MAX_CANDIDATES
            axis = [c for c in cands if c[2] == 0 or c[3] == 0]
            cands = [cands[int(i * step)] for i in range(MAX_CANDIDATES)] + axis[:MAX_CANDIDATES]
        best, bestc = None, None
        for c in cands:
            cost = self._cost(segs, c)
            if cost is not None and (bestc is None or cost < bestc):
                best, bestc = c, cost
        if best is None:                     # degenerate (overlapping lines): accept as is
            return self.subsector(segs)
        front, back = self.split_segs(segs, best)
        if not front or not back:
            return self.subsector(segs)
        bf, bb = self.bbox(front), self.bbox(back)
        rf = self.build(front)
        rb = self.build(back)
        self.nodes.append((best, bf, bb, rf, rb))
        return len(self.nodes) - 1


def blockmap(verts, lines):
    xs = [v[0] for v in verts]
    ys = [v[1] for v in verts]
    x0, y0 = min(xs) - 8, min(ys) - 8
    cols = (max(xs) - x0) // 128 + 1
    rows = (max(ys) - y0) // 128 + 1
    cells = [[] for _ in range(cols * rows)]
    for li, l in enumerate(lines):
        (ax, ay), (bx, by) = verts[l[0]], verts[l[1]]
        c0, c1 = max(0, min(ax, bx) - x0 - 1) // 128, min(cols - 1, (max(ax, bx) - x0 + 1) // 128)
        r0, r1 = max(0, min(ay, by) - y0 - 1) // 128, min(rows - 1, (max(ay, by) - y0 + 1) // 128)
        for r in range(r0, r1 + 1):
            for c in range(c0, c1 + 1):
                if _seg_hits_box(ax, ay, bx, by, x0 + c * 128 - 1, y0 + r * 128 - 1, x0 + c * 128 + 129, y0 + r * 128 + 129):
                    cells[r * cols + c].append(li)
    head = 4 + cols * rows
    offs, body = [], []
    for cell in cells:
        offs.append(head + len(body))
        body += [0] + cell + [0xFFFF]
    return struct.pack('<hhHH', x0, y0, cols, rows) + struct.pack('<%dH' % len(offs), *offs) + \
        struct.pack('<%dH' % len(body), *body)


def _seg_hits_box(ax, ay, bx, by, x0, y0, x1, y1):
    t0, t1, dx, dy = 0.0, 1.0, bx - ax, by - ay
    for p, q in ((-dx, ax - x0), (dx, x1 - ax), (-dy, ay - y0), (dy, y1 - ay)):
        if p == 0:
            if q < 0:
                return False
        else:
            t = q / p
            if p < 0:
                t0 = max(t0, t)
            else:
                t1 = min(t1, t)
            if t0 > t1:
                return False
    return True


def build(lumps):
    verts, lines, sides = _parse(lumps)
    b = Builder(verts, lines, sides)
    root = b.build(b.initial_segs())
    if root & 0x8000:                         # single convex area: Doom still needs one node
        b.nodes.append(((0, 0, 1, 0), b.bbox(b.segs_out), b.bbox(b.segs_out), root, root))
    out = dict(lumps)
    out['VERTEXES'] = b''.join(struct.pack('<hh', *v) for v in b.verts)
    out['LINEDEFS'] = b''.join(struct.pack('<HHHHHHH', *l) for l in b.lines)
    segs = bytearray()
    for s in b.segs_out:
        v1, v2, li, d = s[:4]
        ang = int(round(math.atan2(s[8] - s[6], s[7] - s[5]) * 32768 / math.pi)) & 0xFFFF
        l = b.lines[li]
        start = b.verts[l[0] if d == 0 else l[1]]
        off = int(round(math.hypot(b.verts[v1][0] - start[0], b.verts[v1][1] - start[1])))
        segs += struct.pack('<HHHHHh', v1, v2, ang, li, d, off)
    out['SEGS'] = bytes(segs)
    out['SSECTORS'] = b''.join(struct.pack('<HH', *s) for s in b.ssectors)
    nodes = bytearray()
    for (x, y, dx, dy), bf, bb, rf, rb in b.nodes:
        nodes += struct.pack('<hhhh', x, y, dx, dy) + struct.pack('<hhhh', *bf) + struct.pack('<hhhh', *bb) + \
            struct.pack('<HH', rf, rb)
    out['NODES'] = bytes(nodes)
    out['BLOCKMAP'] = blockmap(b.verts, b.lines)
    nsec = len(lumps['SECTORS']) // 26
    out['REJECT'] = bytes((nsec * nsec + 7) // 8)
    out['_stats'] = {'verts': len(b.verts), 'segs': len(b.segs_out), 'ssectors': len(b.ssectors),
                     'nodes': len(b.nodes), 'split_verts': len(b.verts) - len({v for l in b.lines for v in l[:2]})}
    return out


def main():
    d = sys.argv[1]
    names = ('THINGS', 'LINEDEFS', 'SIDEDEFS', 'VERTEXES', 'SECTORS', 'SEGS', 'SSECTORS', 'NODES', 'REJECT', 'BLOCKMAP')
    lumps = {n: open(os.path.join(d, n), 'rb').read() for n in names}
    out = build(lumps)
    for n in names:
        open(os.path.join(d, n), 'wb').write(out[n])
    print(d, out['_stats'])


if __name__ == '__main__':
    main()
