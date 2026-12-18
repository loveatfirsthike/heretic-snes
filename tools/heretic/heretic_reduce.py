"""Strip non-functional geometry from a Heretic map before splitting:
  merge   - sectors with the same floor/ceiling as a neighbour (only light/flat differ) join it
  flatten - unreachable decorative blocks inside a single sector (no one-sided lines) vanish into it
  void    - unreachable alcoves/windows become plain wall (the sector is removed)
Tagged sectors, sectors with a special (secret, damage, light FX) and anything holding a key, weapon
or artifact are left alone. Returns new Heretic-format lumps (rebuilt nodes) and a report."""
import collections
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(__file__))
import nodebuild                                         # noqa: E402
from heretic_progress import Map, check, KEY_THINGS      # noqa: E402

DECOR_MAX = 64                     # a decorative block at most this tall is flattened
MONSTERS = {6, 7, 9, 15, 64, 65, 66, 68, 69, 70, 90, 92, 5, 45, 46}
KEEP_THINGS = set(KEY_THINGS) | {2001, 2002, 2003, 2004, 2005, 53, 34, 35, 36, 30, 32, 33, 83, 84, 85, 86, 75}


def classify(m, full):
    tagged = {L[4] for L in m.lines if L[3] and L[4]} | {666}
    nb = collections.defaultdict(set)
    one_sided = collections.Counter()
    for v1, v2, fl, sp, tg, s1, s2 in m.lines:
        a = m.side_sec(s1)
        if s2 == 0xFFFF:
            one_sided[a] += 1
            continue
        b = m.side_sec(s2)
        if a != b:
            nb[a].add(b)
            nb[b].add(a)
    special_secs = set()                   # sectors owning a line with an action (switch, door, trigger)
    for v1, v2, fl, sp, tg, s1, s2 in m.lines:
        if sp:
            special_secs.add(m.side_sec(s1))
            if s2 != 0xFFFF:
                special_secs.add(m.side_sec(s2))
    holds = collections.defaultdict(set)
    for x, y, a, t, f in m.things:
        holds[m.sector_at(x, y)].add(t)
    merge, flatten, void = {}, {}, set()
    for s in range(len(m.secs)):
        f, c, ft, ct, light, spec, tag = m.secs[s]
        if tag in tagged or spec or s in special_secs or f >= c:
            continue
        reach = s in full['reach']
        same = [n for n in sorted(nb[s]) if m.secs[n][:2] == (f, c) and not m.secs[n][5]
                and m.secs[n][6] not in tagged and n not in special_secs]
        if same:
            merge[s] = same[0]
        elif not reach and len(nb[s]) == 1 and not one_sided[s]:
            n = next(iter(nb[s]))
            if m.secs[n][1] == c and 0 < f - m.secs[n][0] <= DECOR_MAX and not holds[s] & KEEP_THINGS:
                flatten[s] = n
        elif not reach and nb[s] and not holds[s] & KEEP_THINGS and any(n in full['reach'] for n in nb[s]):
            void.add(s)
    return merge, flatten, void


DECOR = {25, 26, 27, 28, 29, 37, 47, 48, 51, 87, 94, 95, 96}       # hanging skulls, chandeliers, pods...


def move_out(m, s, x, y, void):
    """Spot inside the nearest kept neighbour, across the boundary line closest to (x, y)."""
    import math
    best = None
    for v1, v2, fl, sp, tg, s1, s2 in m.lines:
        if s2 == 0xFFFF:
            continue
        a, b = m.side_sec(s1), m.side_sec(s2)
        if s not in (a, b):
            continue
        o = b if a == s else a
        if o in void or o == s:
            continue
        (x1, y1), (x2, y2) = m.verts[v1], m.verts[v2]
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        d = math.hypot(mx - x, my - y)
        if best is None or d < best[0]:
            ln = math.hypot(x2 - x1, y2 - y1) or 1
            nx, ny = (y2 - y1) / ln, -(x2 - x1) / ln       # front side normal
            if o == b:
                nx, ny = -nx, -ny
            best = (d, mx, my, nx, ny, o)
    if best is None:
        return None
    _, mx, my, nx, ny, o = best
    for dist in (40, 56, 72, 32, 24):
        px, py = int(mx + nx * dist), int(my + ny * dist)
        if m.sector_at(px, py) == o:
            return px, py
    return None


def reduce_map(lumps, log=None, ops=('merge', 'flatten', 'void')):
    m = Map(lumps)
    full = check(m)
    merge, flatten, void = classify(m, full)
    merge = merge if 'merge' in ops else {}
    flatten = flatten if 'flatten' in ops else {}
    void = void if 'void' in ops else set()
    target = {}
    parent = list(range(len(m.secs)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for s, n in list(merge.items()) + list(flatten.items()):
        if n in void:
            continue
        a, b = find(s), find(n)
        if a != b:
            parent[a] = b
    for s in range(len(m.secs)):
        target[s] = find(s)
    keep = sorted({target[s] for s in range(len(m.secs)) if s not in void})
    newid = {s: i for i, s in enumerate(keep)}

    raw_sides = [bytearray(lumps['SIDEDEFS'][i:i + 30]) for i in range(0, len(lumps['SIDEDEFS']), 30)]
    sides_out, lines_out = [], []

    def side(sd, sec):
        b = bytearray(raw_sides[sd])
        struct.pack_into('<H', b, 28, newid[sec])
        sides_out.append(bytes(b))
        return len(sides_out) - 1
    dropped_lines = 0
    for v1, v2, fl, sp, tg, s1, s2 in m.lines:
        a = target[m.side_sec(s1)] if m.side_sec(s1) not in void else None
        b = None
        if s2 != 0xFFFF:
            b = target[m.side_sec(s2)] if m.side_sec(s2) not in void else None
        if a is None and b is None:
            continue
        if s2 != 0xFFFF and a is not None and b is not None:
            if a == b and not sp and raw_sides[s1][20:28].rstrip(b'\0') in (b'', b'-') \
                    and raw_sides[s2][20:28].rstrip(b'\0') in (b'', b'-'):
                dropped_lines += 1           # internal line of a merged sector: nothing to draw
                continue
            lines_out.append([v1, v2, fl, sp, tg, side(s1, a), side(s2, b)])
            continue
        if s2 == 0xFFFF:
            lines_out.append([v1, v2, fl, sp, tg, side(s1, a), 0xFFFF])
            continue
        # one side voided: solid wall facing the kept side, textured from its upper/lower
        ks, kd, va, vb = (s1, a, v1, v2) if a is not None else (s2, b, v2, v1)
        sd = bytearray(raw_sides[ks])
        if sd[20:28].rstrip(b'\0') in (b'', b'-'):
            for rng in (slice(12, 20), slice(4, 12)):
                if sd[rng].rstrip(b'\0') not in (b'', b'-'):
                    sd[20:28] = sd[rng]
                    break
        struct.pack_into('<H', sd, 28, newid[kd])
        sides_out.append(bytes(sd))
        lines_out.append([va, vb, (fl & ~0x04) | 0x01, sp if a is not None else 0, tg if a is not None else 0,
                          len(sides_out) - 1, 0xFFFF])
    sectors = b''.join(lumps['SECTORS'][s * 26:(s + 1) * 26] for s in keep)
    things = bytearray()
    dropped_things = collections.Counter()
    moved_things = collections.Counter()
    for x, y, a, t, f in m.things:
        s = m.sector_at(x, y)
        if s in void:
            spot = None if t in DECOR else move_out(m, s, x, y, void)
            if spot is None:
                dropped_things[t] += 1
                continue
            x, y = spot
            moved_things[t] += 1
        things += struct.pack('<hhHHH', x, y, a, t, f)
    out = nodebuild.build({'THINGS': bytes(things), 'SECTORS': sectors, 'VERTEXES': lumps['VERTEXES'],
                           'SIDEDEFS': b''.join(sides_out),
                           'LINEDEFS': b''.join(struct.pack('<HHHHHHH', *l) for l in lines_out)})
    rep = {'sectors_before': len(m.secs), 'sectors_after': len(keep), 'merged': len(merge),
           'flattened': len(flatten), 'voided': len(void), 'lines_before': len(m.lines),
           'lines_after': len(lines_out), 'internal_lines_dropped': dropped_lines,
           'things_dropped': dict(dropped_things), 'things_moved': dict(moved_things), 'void': sorted(void), 'flatten': sorted(flatten),
           'merge': sorted(merge)}
    return out, rep


def simplify_lines(lumps, tol=4.0):
    """Merge chains of near-collinear lines (curves) where a vertex joins exactly two lines with the
    same sides, textures, flags and no special: the wall moves at most `tol` units."""
    import math
    verts = [struct.unpack_from('<hh', lumps['VERTEXES'], i) for i in range(0, len(lumps['VERTEXES']), 4)]
    lines = [list(struct.unpack_from('<HHHHHHH', lumps['LINEDEFS'], i)) for i in range(0, len(lumps['LINEDEFS']), 14)]
    sides = [lumps['SIDEDEFS'][i:i + 30] for i in range(0, len(lumps['SIDEDEFS']), 30)]

    def sig(sd):
        if sd == 0xFFFF:
            return None
        s = sides[sd]
        return (s[4:28], struct.unpack_from('<H', s, 28)[0])
    removed = [[] for _ in lines]                         # vertices folded into each line
    alive = [True] * len(lines)
    changed = True
    while changed:
        changed = False
        at = collections.defaultdict(list)
        for i, L in enumerate(lines):
            if alive[i]:
                at[L[0]].append(i)
                at[L[1]].append(i)
        for v, ls in at.items():
            if len(ls) != 2:
                continue
            i, j = ls
            A, B = lines[i], lines[j]
            if A[1] != v:
                i, j, A, B = j, i, B, A
            if A[1] != v or B[0] != v or A[0] == B[1]:
                continue
            if A[3] or B[3] or A[4] or B[4] or A[2] != B[2]:
                continue
            if sig(A[5]) != sig(B[5]) or sig(A[6]) != sig(B[6]):
                continue
            (ax, ay), (bx, by) = verts[A[0]], verts[B[1]]
            ln = math.hypot(bx - ax, by - ay)
            if ln < 1:
                continue
            pts = removed[i] + removed[j] + [v]
            if max(abs((bx - ax) * (ay - verts[p][1]) - (ax - verts[p][0]) * (by - ay)) / ln for p in pts) > tol:
                continue
            A[1] = B[1]
            removed[i] = pts
            alive[j] = False
            changed = True
            break
    out = [L for i, L in enumerate(lines) if alive[i]]
    new = dict(lumps)
    new['LINEDEFS'] = b''.join(struct.pack('<HHHHHHH', *L) for L in out)
    return nodebuild.build(new), len(lines) - len(out)

def _seg_cross(p1, p2, p3, p4):
    """Proper intersection of segments p1p2 and p3p4 (shared endpoints don't count)."""
    def orient(a, b, c):
        v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        return (v > 0) - (v < 0)
    if p1 in (p3, p4) or p2 in (p3, p4):
        return False
    o1, o2, o3, o4 = orient(p1, p2, p3), orient(p1, p2, p4), orient(p3, p4, p1), orient(p3, p4, p2)
    if o1 != o2 and o3 != o4:
        return True
    return False


def simplify_outline(lumps, tol=16.0):
    """Flatten small wall details: chains of plain one-sided walls of one sector (between vertices
    that touch anything else) are re-drawn with Douglas-Peucker within `tol` units, as long as a
    new wall crosses no other line. Things left outside their sector are moved back inside."""
    import math
    verts = [struct.unpack_from('<hh', lumps['VERTEXES'], i) for i in range(0, len(lumps['VERTEXES']), 4)]
    lines = [list(struct.unpack_from('<HHHHHHH', lumps['LINEDEFS'], i)) for i in range(0, len(lumps['LINEDEFS']), 14)]
    side_sec = lambda sd: struct.unpack_from('<H', lumps['SIDEDEFS'], sd * 30 + 28)[0]
    m0 = Map(lumps)
    thing_sec = [m0.sector_at(x, y) for x, y, a, t, f in m0.things]
    deg = collections.Counter()
    fixed = set()
    for L in lines:
        deg[L[0]] += 1
        deg[L[1]] += 1
        if L[6] != 0xFFFF or L[3] or L[4]:
            fixed.update((L[0], L[1]))
    nxt = {}
    for i, L in enumerate(lines):
        if L[6] == 0xFFFF and not L[3] and not L[4]:
            nxt[L[0]] = i
    for v, c in deg.items():
        if c != 2:
            fixed.add(v)
    # chains: start at fixed vertices (or anywhere on closed loops)
    used, chains = set(), []
    starts = [v for v in nxt if v in fixed] + [v for v in nxt if v not in fixed]
    for v0 in starts:
        if nxt.get(v0) in used:
            continue
        chain, ids, v = [v0], [], v0
        sec = side_sec(lines[nxt[v0]][5])
        while v in nxt and nxt[v] not in used and side_sec(lines[nxt[v]][5]) == sec \
                and lines[nxt[v]][2] == lines[nxt[v0]][2]:
            i = nxt[v]
            used.add(i)
            ids.append(i)
            v = lines[i][1]
            chain.append(v)
            if v in fixed or v == v0:
                break
        if len(ids) >= 2:
            chains.append((chain, ids))
    keep_lines = [True] * len(lines)
    new_lines = []
    all_segs = [(tuple(verts[L[0]]), tuple(verts[L[1]])) for L in lines]

    def dp(chain, lo, hi):
        """Douglas-Peucker over chain[lo..hi]; returns kept indices into chain."""
        if hi - lo < 2:
            return [lo, hi]
        (ax, ay), (bx, by) = verts[chain[lo]], verts[chain[hi]]
        ln = math.hypot(bx - ax, by - ay)
        best, bi = -1, lo + 1
        for k in range(lo + 1, hi):
            px, py = verts[chain[k]]
            d = abs((bx - ax) * (ay - py) - (ax - px) * (by - ay)) / ln if ln else math.hypot(px - ax, py - ay)
            if d > best:
                best, bi = d, k
        if best <= tol and ln > 0:
            return [lo, hi]
        return dp(chain, lo, bi)[:-1] + dp(chain, bi, hi)
    saved = 0
    for chain, ids in chains:
        simp = dp(chain, 0, len(chain) - 1)
        if len(simp) - 1 >= len(ids):
            continue
        # every new segment must cross no existing line (other than the ones it replaces)
        ok = True
        mine = set(ids)
        for a, b in zip(simp, simp[1:]):
            pa, pb = tuple(verts[chain[a]]), tuple(verts[chain[b]])
            for k, (q1, q2) in enumerate(all_segs):
                if k in mine or not keep_lines[k]:
                    continue
                if _seg_cross(pa, pb, q1, q2):
                    ok = False
                    break
            if not ok:
                break
        if not ok:
            continue
        # map each new segment to the first old line it replaces (keeps its texture side)
        for a, b in zip(simp, simp[1:]):
            src = lines[ids[a]]
            new_lines.append([chain[a], chain[b], src[2], 0, 0, src[5], 0xFFFF])
        for i in ids:
            keep_lines[i] = False
        saved += len(ids) - (len(simp) - 1)
    out_lines = [L for i, L in enumerate(lines) if keep_lines[i]] + new_lines
    new = dict(lumps)
    new['LINEDEFS'] = b''.join(struct.pack('<HHHHHHH', *L) for L in out_lines)
    # things now outside their sector: move inside, next to the nearest wall of that sector
    m1 = Map(new)
    things = bytearray()
    moved = 0
    for (x, y, a, t, f), s0 in zip(m0.things, thing_sec):
        if s0 is not None and not _inside(m1, s0, x, y):
            best = None
            for (p, q) in m1.seglist[s0]:
                (x1, y1), (x2, y2) = p, q
                dx, dy = x2 - x1, y2 - y1
                L2 = dx * dx + dy * dy or 1
                u = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / L2))
                px, py = x1 + u * dx, y1 + u * dy
                d = math.hypot(px - x, py - y)
                if best is None or d < best[0]:
                    best = (d, px, py)
            if best:
                _, px, py = best
                for step in (24, 32, 40, 16):           # step inward toward the sector
                    for ang in range(0, 360, 30):
                        cx = px + step * math.cos(math.radians(ang))
                        cy = py + step * math.sin(math.radians(ang))
                        if _inside(m1, s0, cx, cy):
                            x, y = int(cx), int(cy)
                            moved += 1
                            break
                    else:
                        continue
                    break
        things += struct.pack('<hhHHH', x, y, a, t, f)
    new['THINGS'] = bytes(things)
    return nodebuild.build(new), saved, moved


def _inside(m, s, x, y):
    """Even-odd test of point against sector s's boundary lines."""
    odd = False
    for (x1, y1), (x2, y2) in m.seglist[s]:
        if (y1 > y) != (y2 > y):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if xi > x:
                odd = not odd
    return odd

if __name__ == '__main__':
    from heretic_progress import load_maps
    maps = load_maps(sys.argv[1])
    for name in sys.argv[2:]:
        out, rep = reduce_map(maps[name])
        rm = Map(out)
        r0, r1 = check(Map(maps[name])), check(rm)
        print(name, {k: v for k, v in rep.items() if k not in ('void', 'flatten', 'merge')})
        print('   progression before: keys', sorted(r0['keys']), 'exits', sorted(r0['exits']),
              '| after: keys', sorted(r1['keys']), 'exits', sorted(r1['exits']), 'reach', len(r1['reach']), '/', len(rm.secs))
