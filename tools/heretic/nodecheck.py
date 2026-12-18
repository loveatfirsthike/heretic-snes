"""Check a node build: every probe point must land (via the BSP) in a subsector of the sector
that really contains it (point-in-polygon over the sector's lines).

Probes: every thing, plus a grid of points; a grid point counts only where the original nodes
and the polygon test agree (avoids sliver ambiguity on lines).

usage: py tools/heretic/nodecheck.py HERETIC/HERETIC1.WAD E1M1 [E1M2 ...]
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from heretic_convert import read_wad, is_map_marker, MAP_LUMPS   # noqa: E402
import nodebuild                                                  # noqa: E402


def bsp_sector(l, x, y):
    nodes = [struct.unpack_from('<hhhh8h2H', l['NODES'], i) for i in range(0, len(l['NODES']), 28)]
    ss = [struct.unpack_from('<HH', l['SSECTORS'], i) for i in range(0, len(l['SSECTORS']), 4)]
    segs = l['SEGS']
    lines = l['LINEDEFS']
    sides = l['SIDEDEFS']
    n = len(nodes) - 1
    while not n & 0x8000:
        nx, ny, dx, dy = nodes[n][:4]
        front = dx * (y - ny) - dy * (x - nx) <= 0
        n = nodes[n][12] if front else nodes[n][13]
    first = ss[n & 0x7FFF][1]
    li, d = struct.unpack_from('<HH', segs, first * 12 + 6)
    side = struct.unpack_from('<H', lines, li * 14 + 10 + 2 * d)[0]
    return struct.unpack_from('<H', sides, side * 30 + 28)[0]


def poly_sector(l, x, y):
    """Sector of the nearest line crossed by a ray towards +x (the side facing the point)."""
    verts = [struct.unpack_from('<hh', l['VERTEXES'], i) for i in range(0, len(l['VERTEXES']), 4)]
    best, bs = None, None
    for i in range(0, len(l['LINEDEFS']), 14):
        v1, v2, _, _, _, s1, s2 = struct.unpack_from('<HHHHHHH', l['LINEDEFS'], i)
        (x1, y1), (x2, y2) = verts[v1], verts[v2]
        if (y1 > y) == (y2 > y):
            continue
        xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
        if xi <= x or (best is not None and xi >= best):
            continue
        best = xi
        right = (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1) < 0     # point on the right = front side
        s = s1 if right else s2
        bs = None if s == 0xFFFF else struct.unpack_from('<H', l['SIDEDEFS'], s * 30 + 28)[0]
    return bs


def main():
    _, lumps = read_wad(sys.argv[1])
    maps, cur = {}, None
    for nm, d in lumps:
        if is_map_marker(nm):
            cur = nm; maps[nm] = {}
        elif cur and nm in MAP_LUMPS:
            maps[cur][nm] = d
        else:
            cur = None
    for name in sys.argv[2:]:
        orig = maps[name]
        t = time.time()
        new = nodebuild.build(orig)
        dt = time.time() - t
        verts = [struct.unpack_from('<hh', orig['VERTEXES'], i) for i in range(0, len(orig['VERTEXES']), 4)]
        xs, ys = [v[0] for v in verts], [v[1] for v in verts]
        probes = [struct.unpack_from('<hh', orig['THINGS'], i) for i in range(0, len(orig['THINGS']), 10)]
        probes += [(x + 0.37, y + 0.53) for x in range(min(xs), max(xs), 48) for y in range(min(ys), max(ys), 48)]
        bad = checked = 0
        for x, y in probes:
            ps = poly_sector(orig, x, y)
            if ps is None or bsp_sector(orig, x, y) != ps:
                continue                 # outside the map, or ambiguous for the original nodes too
            checked += 1
            if bsp_sector(new, x, y) != ps:
                bad += 1
        st = new['_stats']
        print(f'{name}: {dt:.1f}s  verts {st["verts"]} (split +{st["split_verts"]}; original lump {len(verts)}), '
              f'segs {st["segs"]}, ssectors {st["ssectors"]}, nodes {st["nodes"]}  |  probes {checked}, wrong {bad}')


if __name__ == '__main__':
    main()
