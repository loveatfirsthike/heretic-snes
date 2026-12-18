"""Split an oversized Heretic map into parts that fit the Reality Engine (rle.i limits).

A part is a subset of sectors. Lines between kept and dropped sectors become one-sided walls.
The transition into the next part is an exit: the next part's first sector is kept as a small
vestibule, and walking into it (W1 exit, type 52) ends the part. The next part starts there with
the keys the player found earlier. Every part is rebuilt with nodebuild.py and must pass
heretic_progress.check: start -> all keys it needs -> its exit (and any original secret exit
inside it).

Partitioning: sectors are ordered by when the progression model first reaches them. A seam is
then slid locally (moving boundary sectors) to minimise the sealing cost (visible opening
length, doors cheap) under the per-part limits.
"""
import collections
import math
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(__file__))
import nodebuild                                         # noqa: E402
from heretic_progress import (Map, check, load_maps, KEY_THINGS, LOCKS, MANUAL_DOORS,   # noqa: E402
                              EXIT, thing_ok)

LIMIT_SECTORS, LIMIT_LINES, LIMIT_VERTS = 205, 1118, 1056
TARGET_SECTORS, TARGET_LINES = 198, 1090          # headroom for the exit vestibule
KEY_TYPE = {'yellow': 80, 'blue': 79, 'green': 73}
DOOR_DISCOUNT = 0.15


# ---------------------------------------------------------------------------
def seam_weights(m):
    """Cost of cutting between two sectors: visible opening length (doors discounted)."""
    doors = set()
    for v1, v2, fl, sp, tg, s1, s2 in m.lines:
        if sp in MANUAL_DOORS and s2 != 0xFFFF:
            doors.add(m.side_sec(s2))
    w = collections.Counter()
    for v1, v2, fl, sp, tg, s1, s2 in m.lines:
        if s2 == 0xFFFF:
            continue
        a, b = m.side_sec(s1), m.side_sec(s2)
        if a == b:
            continue
        (x1, y1), (x2, y2) = m.verts[v1], m.verts[v2]
        ln = math.hypot(x2 - x1, y2 - y1)
        opening = min(m.secs[a][1], m.secs[b][1]) - max(m.secs[a][0], m.secs[b][0])
        cost = ln if opening > 0 else ln * 0.1
        if a in doors or b in doors:
            cost *= DOOR_DISCOUNT
        w[frozenset((a, b))] += cost
    return w, doors


def part_lines(m, part):
    return sum(1 for v1, v2, fl, sp, tg, s1, s2 in m.lines
               if m.side_sec(s1) in part or (s2 != 0xFFFF and m.side_sec(s2) in part))


def refine(m, labels, weights, nparts, rounds=40, pinned=()):
    """Local search: move boundary sectors to a neighbouring part when that lowers the seam cost
    and keeps both parts under target. labels: {sector: part index}."""
    nb = collections.defaultdict(dict)
    for k, c in weights.items():
        a, b = tuple(k)
        nb[a][b] = c
        nb[b][a] = c
    sizes = collections.Counter(labels.values())
    lines = {p: part_lines(m, {s for s, q in labels.items() if q == p}) for p in range(nparts)}
    line_cnt = collections.Counter()
    for v1, v2, fl, sp, tg, s1, s2 in m.lines:
        line_cnt[m.side_sec(s1)] += 1
        if s2 != 0xFFFF:
            line_cnt[m.side_sec(s2)] += 1
    for _ in range(rounds):
        moved = 0
        for s in sorted(labels):
            if s in pinned:
                continue
            p = labels[s]
            gain = collections.Counter()
            for o, c in nb[s].items():
                gain[labels[o]] += c
            for q, gq in gain.items():
                if q == p or gq <= gain[p]:
                    continue
                if sizes[q] + 1 > TARGET_SECTORS or lines[q] + line_cnt[s] > TARGET_LINES:
                    continue
                labels[s] = q
                sizes[p] -= 1; sizes[q] += 1
                lines[p] -= line_cnt[s]; lines[q] += line_cnt[s]
                moved += 1
                break
        if not moved:
            break
    return labels


def seam_cost(labels, weights):
    return sum(c for k, c in weights.items() if len({labels[x] for x in k}) > 1)


# ---------------------------------------------------------------------------
# Effects of triggers left behind in an earlier part, applied to this part's sectors up front.
DOOR_OPEN = {2, 4, 29, 46, 61, 63, 86, 90, 100, 103}
FLOOR_LOWEST = {23, 38, 60, 82}
FLOOR_HIGHEST = {19, 45, 83, 102}
FLOOR_HIGHEST_8 = {36, 70, 71, 98}
FLOOR_LOWEST_CEIL = {5, 24, 64, 91, 101}
FLOOR_NEXT = {18, 20, 22, 47, 68, 69, 95}
FLOOR_24 = {58, 59, 92, 93}
CEIL_HIGHEST = {40}
LIFTS = {10, 21, 62, 88, 120, 121, 122, 123}
STAIR_STEP = {7: 8, 8: 8, 106: 16, 107: 16}


def pre_apply(m, sec_bytes, lines, keep, log, lifts=None):
    """sec_bytes: {orig sector: bytearray(26)}; lines: line indices whose effect happened earlier."""
    def nb_h(s, idx):
        return [m.secs[n][idx] for n in m.near[s]]
    for li in sorted(lines):
        v1, v2, fl, sp, tg, s1, s2 = m.lines[li]
        targets = [s for s in m.by_tag.get(tg, ()) if s in keep]
        if not targets:
            continue
        for s in targets:
            f, c = m.secs[s][0], m.secs[s][1]
            nf, nc = nb_h(s, 0) or [f], nb_h(s, 1) or [c]
            if sp in DOOR_OPEN:
                c = min(nc) - 4
            elif sp in FLOOR_LOWEST:
                f = min(nf + [f])
            elif sp in FLOOR_HIGHEST:
                f = max(nf)
            elif sp in FLOOR_HIGHEST_8:
                f = max(nf) + 8
            elif sp in FLOOR_LOWEST_CEIL:
                f = min(nc + [c])
            elif sp in FLOOR_NEXT:
                hi = [h for h in nf if h > f]
                f = min(hi) if hi else f
            elif sp in FLOOR_24:
                f += 24
            elif sp in CEIL_HIGHEST:
                c = max(nc + [c])
            elif sp in LIFTS:
                if lifts is not None:
                    lifts[s] = tg
                log.append(f'lift sector {s} (tag {tg}): trigger line {li} left behind -> Use (62) on its faces')
                continue
            elif sp in STAIR_STEP:
                h = f
                for st in m.stair_chain(s):
                    h += STAIR_STEP[sp]
                    if st in sec_bytes:
                        struct.pack_into('<h', sec_bytes[st], 0, h)
                log.append(f'stairs from sector {s} prebuilt (line {li}, special {sp})')
                continue
            else:
                log.append(f'line {li} special {sp} tag {tg}: no pre-apply rule')
                continue
            struct.pack_into('<hh', sec_bytes[s], 0, f, c)
            log.append(f'sector {s}: special {sp} from line {li} -> floor {f} ceiling {c}')

def use_niches(m, keep):
    """Sectors holding a switch/shootable line that the player can use from inside `keep` (switch
    niches are never walked into, so a part would otherwise lose them)."""
    from heretic_progress import USE_LINES, SHOOT_LINES
    add = set()
    for li, (v1, v2, fl, sp, tg, s1, s2) in enumerate(m.lines):
        if sp in USE_LINES or sp in SHOOT_LINES:
            f = m.side_sec(s1)
            if f not in keep and m.use_from(li) & keep:
                add.add(f)
    return add


# ---------------------------------------------------------------------------
def make_part(lumps, m, keep, exit_pairs=(), start=None, give_keys=(), drop_secret=False, earlier=(), log=None,
              no_things=(), key_ahead=40):
    """Build Heretic-format lumps for sectors `keep`.
    exit_pairs: [(inner sector, vestibule sector)] - the vestibule is kept, its lines to the inner
                sector become W1 exits (52); its other two-sided lines become walls.
    start: (x, y, angle) for the player starts; give_keys: keys placed at the start."""
    keep = set(keep)
    vest = {v for _, v in exit_pairs}
    keep |= vest
    keep |= use_niches(m, keep)
    exit_lines = set()
    for li, (v1, v2, fl, sp, tg, s1, s2) in enumerate(m.lines):
        if s2 == 0xFFFF:
            continue
        a, b = m.side_sec(s1), m.side_sec(s2)
        for inner, v in exit_pairs:
            if {a, b} == {inner, v}:
                exit_lines.add(li)
    secmap = {s: i for i, s in enumerate(sorted(keep))}
    sec_bytes = {s: bytearray(lumps['SECTORS'][s * 26:(s + 1) * 26]) for s in keep}
    if earlier:
        lost = set()
        for li, (v1, v2, fl, sp, tg, s1, s2) in enumerate(m.lines):
            if not (sp and tg):
                continue
            a = m.side_sec(s1)
            b = m.side_sec(s2) if s2 != 0xFFFF else None
            stays = a in keep and (b is None or b in keep)
            if not stays and (a in earlier or b in earlier):
                lost.add(li)
        lift_secs = {}
        pre_apply(m, sec_bytes, lost, keep, log if log is not None else [], lift_secs)
    else:
        lift_secs = {}
    raw_sides = [lumps['SIDEDEFS'][i:i + 30] for i in range(0, len(lumps['SIDEDEFS']), 30)]
    sides_out, lines_out = [], []

    def side(sd, sector):
        b = bytearray(raw_sides[sd])
        struct.pack_into('<H', b, 28, secmap[sector])
        sides_out.append(bytes(b))
        return len(sides_out) - 1

    for li, (v1, v2, fl, sp, tg, s1, s2) in enumerate(m.lines):
        a = m.side_sec(s1)
        b = m.side_sec(s2) if s2 != 0xFFFF else None
        ka, kb = a in keep, (b is not None and b in keep)
        if not ka and not kb:
            continue
        if ka and kb:
            if (a in vest) != (b in vest):          # stepping into a vestibule ends the part
                sp2, tg2 = 52, 0
            else:
                sp2, tg2 = sp, tg
            lift, low = (b, a) if b in lift_secs else ((a, b) if a in lift_secs else (None, None))
            if lift is not None and not sp2 and lift != low and m.secs[low][0] < m.secs[lift][0]:
                sp2, tg2 = 62, lift_secs[lift]
                if low != a:                       # Use works from the front side: face the low floor
                    lines_out.append([v2, v1, fl, sp2, tg2, side(s2, b), side(s1, a)])
                    continue
            lines_out.append([v1, v2, fl, sp2, tg2, side(s1, a), side(s2, b)])
            continue
        # one side dropped: a solid wall facing the kept sector
        if ka:
            keep_sd, keep_sec, drop_sec, va, vb = s1, a, b, v1, v2
        else:
            keep_sd, keep_sec, drop_sec, va, vb = s2, b, a, v2, v1
        sd = bytearray(raw_sides[keep_sd])
        upper, lower, mid = sd[4:12], sd[12:20], sd[20:28]
        if mid.rstrip(b'\0') in (b'', b'-'):
            if drop_sec is not None and m.secs[drop_sec][0] > m.secs[keep_sec][0] and lower.rstrip(b'\0') not in (b'', b'-'):
                tex = lower
            elif upper.rstrip(b'\0') not in (b'', b'-'):
                tex = upper
            elif lower.rstrip(b'\0') not in (b'', b'-'):
                tex = lower
            else:
                tex = raw_sides[s1][20:28] if raw_sides[s1][20:28].rstrip(b'\0') not in (b'', b'-') else b'GRSTNPB\0'
            sd[20:28] = tex
        struct.pack_into('<H', sd, 28, secmap[keep_sec])
        sides_out.append(bytes(sd))
        # keep use-specials that still work on a one-sided wall (switches); drop doors/walks
        sp2 = sp if (sp and sp not in MANUAL_DOORS and sp in (7, 9, 11, 14, 15, 18, 20, 21, 23, 29, 41, 42, 43,
                                                            45, 49, 50, 51, 55, 60, 61, 62, 63, 64, 65, 66, 67,
                                                            68, 69, 70, 71, 101, 102, 103, 107)) and ka else 0
        lines_out.append([va, vb, (fl & ~0x04) | 0x01, sp2, tg if sp2 else 0, len(sides_out) - 1, 0xFFFF])

    sectors = b''.join(bytes(sec_bytes[s]) for s in sorted(keep))
    if drop_secret:
        for ln in lines_out:
            if ln[3] in (51, 105):
                ln[3] = 0
    things = bytearray()
    starts_done = False
    for x, y, a, t, f in m.things:
        if t in (1, 2, 3, 4) and start is not None:
            if not starts_done:
                sx, sy, sa = start
                for pn in (1, 2, 3, 4):
                    things += struct.pack('<hhHHH', sx, sy, sa, pn, 7)
                starts_done = True
            continue
        s = m.sector_at(x, y)
        if s in keep and s not in vest and s not in no_things:
            things += struct.pack('<hhHHH', x, y, a, t, f)
    if start is not None:
        sx, sy, sa = start
        for i, k in enumerate(sorted(give_keys)):
            ang = math.radians(sa)
            if key_ahead > 0:     # in a line along the path ahead (the engine misses keys off to the side)
                ox, oy = int(sx + (key_ahead + 8 * i) * math.cos(ang)), int(sy + (key_ahead + 8 * i) * math.sin(ang))
            else:
                ox = int(sx + key_ahead * math.cos(ang) + (i - 1) * 24 * math.sin(ang))
                oy = int(sy + key_ahead * math.sin(ang) - (i - 1) * 24 * math.cos(ang))
            things += struct.pack('<hhHHH', ox, oy, 0, KEY_TYPE[k], 7)
    out = {'THINGS': bytes(things), 'SECTORS': sectors, 'VERTEXES': lumps['VERTEXES'],
           'SIDEDEFS': b''.join(sides_out),
           'LINEDEFS': b''.join(struct.pack('<HHHHHHH', *l) for l in lines_out)}
    return nodebuild.build(out), secmap


def vestibule_start(m, inner, vest, part=None, order=None):
    """A start spot just inside the vestibule across its longest line to the inner sector,
    facing away from the inner sector (into the next part)."""
    if m.secs[vest][0] >= m.secs[vest][1] and part is not None:     # closed door: start past it
        nxt = [s for s in m.near[vest] if s in part and s != inner and m.secs[s][1] - m.secs[s][0] >= 56]
        if nxt:
            nxt.sort(key=lambda s: (order or {}).get(s, 1 << 30))
            return vestibule_start(m, vest, nxt[0])
    best = None
    for v1, v2, fl, sp, tg, s1, s2 in m.lines:
        if s2 == 0xFFFF or {m.side_sec(s1), m.side_sec(s2)} != {inner, vest}:
            continue
        (x1, y1), (x2, y2) = m.verts[v1], m.verts[v2]
        ln = math.hypot(x2 - x1, y2 - y1)
        if best is None or ln > best[0]:
            best = (ln, x1, y1, x2, y2, m.side_sec(s1) == vest)
    ln, x1, y1, x2, y2, vest_front = best
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2
    nx, ny = (y2 - y1) / ln, -(x2 - x1) / ln          # right-hand normal = front side
    if not vest_front:
        nx, ny = -nx, -ny
    for d in (32, 24, 40, 16, 48, 64):
        px, py = mx + nx * d, my + ny * d
        if m.sector_at(px, py) == vest:
            break
    ang = int(round(math.degrees(math.atan2(ny, nx)) / 45.0)) * 45 % 360
    return int(px), int(py), ang


def repair(m, labels, weights, nparts, pinned=()):
    """Move boundary sectors out of parts over the target until all fit (cheapest seam increase)."""
    nb = collections.defaultdict(dict)
    for k, c in weights.items():
        a, b = tuple(k)
        nb[a][b] = c
        nb[b][a] = c
    for _ in range(4000):
        parts = {p: {s for s, q in labels.items() if q == p} for p in range(nparts)}
        stats = {p: (len(S), part_lines(m, S)) for p, S in parts.items()}
        over = [p for p, (s, l) in stats.items() if s > TARGET_SECTORS or l > TARGET_LINES]
        if not over:
            return labels
        p = over[0]
        best = None
        for s in parts[p]:
            if s in pinned:
                continue
            for q in {labels[o] for o in nb[s]} - {p}:
                if stats[q][0] + 1 > TARGET_SECTORS:
                    continue
                delta = sum(c for o, c in nb[s].items() if labels[o] == p) - \
                    sum(c for o, c in nb[s].items() if labels[o] == q)
                if best is None or delta < best[0]:
                    best = (delta, s, q)
        if best is None:
            return labels
        labels[best[1]] = best[2]
    return labels


def summary(part_lumps):
    return {'sectors': len(part_lumps['SECTORS']) // 26, 'lines': len(part_lumps['LINEDEFS']) // 14,
            'verts': len(part_lumps['VERTEXES']) // 4}


# ---------------------------------------------------------------------------
def walkable(m, x, y, fl, doors):
    if fl & 1:
        return False
    if y in doors or x in doors:
        return True
    fa, ca, fb, cb = m.secs[x][0], m.secs[x][1], m.secs[y][0], m.secs[y][1]
    return fb - fa <= 24 and min(ca, cb) - max(fa, fb) >= 56


def component(m, start, within, doors):
    seen, todo = {start}, [start]
    while todo:
        a = todo.pop()
        for b in m.near[a]:
            if b in within and b not in seen and (b in doors or a in doors or
                                                 min(m.secs[a][1], m.secs[b][1]) - max(m.secs[a][0], m.secs[b][0]) >= 56):
                seen.add(b)
                todo.append(b)
    return seen


def connect_part(m, Q, start_sec, free, doors, cap=TARGET_SECTORS):
    """Q plus the fewest outside sectors joining every walkable Q region to start_sec (0-1 BFS:
    stepping into a Q sector costs 0, into any other sector 1)."""
    def passable(a, b, fl):
        if fl & 1:
            return False
        if b in free or b in doors or a in doors:
            return True
        fa, ca, fb, cb = m.secs[a][0], m.secs[a][1], m.secs[b][0], m.secs[b][1]
        if a in free:
            fa, ca = fb, max(ca, cb)
        return fb - fa <= 24 and min(ca, cb) - max(fa, fb) >= 56
    adj = collections.defaultdict(list)
    for v1, v2, fl, sp, tg, s1, s2 in m.lines:
        if s2 == 0xFFFF:
            continue
        a, b = m.side_sec(s1), m.side_sec(s2)
        if a != b:
            if passable(a, b, fl):
                adj[a].append(b)
            if passable(b, a, fl):
                adj[b].append(a)
    dist, prev = {start_sec: 0}, {}
    dq = collections.deque([start_sec])
    while dq:
        a = dq.popleft()
        for b in adj[a]:
            nd = dist[a] + (0 if b in Q else 1)
            if nd < dist.get(b, 1 << 30):
                dist[b] = nd
                prev[b] = a
                (dq.appendleft if b in Q else dq.append)(b)
    out = set(Q)
    for s in sorted(Q, key=lambda s: dist.get(s, 1 << 30)):
        if s not in dist:
            continue
        path, c = [], s
        while c in prev and c not in out | {start_sec}:
            c = prev[c]
        c = s
        add = []
        while c != start_sec and c in prev:
            c = prev[c]
            if c not in out:
                add.append(c)
        if len(out) + len(add) <= cap:
            out |= set(add)
    return out


def plan_parts(l, m, labels, nparts, order, doors, p=0, start=None, keys=frozenset(), parts=None, free=None):
    """Depth-first over transition candidates. Returns (ok, [part dicts])."""
    allsec = range(len(m.secs))
    if parts is None:
        parts = [{s for s in allsec if labels[s] == q} for q in range(nparts)]
    if free is None:
        free = check(m)['free']
    parts = list(parts)
    P = parts[p]

    def build(exit_pair):
        log = []
        earlier = set().union(*parts[:p]) if p else set()
        part, secmap = make_part(l, m, P, [exit_pair] if exit_pair else [], start=start, give_keys=keys,
                                 earlier=earlier, log=log)
        r = check(Map(part), keys=keys)
        st = summary(part)
        good = 'exit' in r['exits'] and st['sectors'] <= LIMIT_SECTORS and st['lines'] <= LIMIT_LINES \
            and st['verts'] <= LIMIT_VERTS
        inv = {v: k for k, v in secmap.items()}
        info = {'sectors': P, 'reach_orig': {inv[s] for s in r['reach'] if s in inv}, 'exit_pair': exit_pair, 'start': start, 'keys_in': sorted(keys),
                'keys_out': sorted(r['keys']), 'exits': sorted(r['exits']), 'stats': st,
                'reach': len(r['reach']), 'ok': good, 'log': log, 'lumps': part, 'jumps': len(r['jumps'])}
        return good, info, set(r['keys'])

    def repaired(exit_pair, need_exit_secs):
        """Build; a later part that fails pulls in the sectors of keys/exits it lacks (and the way there)."""
        nonlocal P
        good, info, k = build(exit_pair)
        tries = 0
        while not good and p > 0 and tries < 4:
            tries += 1
            have = set(info['keys_out'])
            targets = {s for kname, s in key_secs if kname not in have} | set(need_exit_secs)
            targets -= P
            if not targets:
                break
            P2 = connect_min(m, P, m.sector_at(start[0], start[1]), keys, cap=LIMIT_SECTORS - 2, targets=targets)
            if P2 == P:
                break
            P = P2
            parts[p] = P
            good, info, k = build(exit_pair)
        return good, info, k

    key_secs = [(KEY_THINGS[t], m.sector_at(x, y)) for x, y, a, t, f in m.things if t in KEY_THINGS]
    if p + 1 == nparts:
        exit_secs = {m.side_sec(s1) for v1, v2, fl, sp, tg, s1, s2 in m.lines if sp in (11, 52)}
        good, info, _ = repaired(None, exit_secs)
        return good, [info]
    Q = parts[p + 1]
    cands = set()
    for v1, v2, fl, sp, tg, s1, s2 in m.lines:
        if s2 == 0xFFFF:
            continue
        a, b = m.side_sec(s1), m.side_sec(s2)
        for x, y in ((a, b), (b, a)):
            if x in P and y in Q and y in order and walkable(m, x, y, fl, doors):
                cands.add((-len(component(m, y, Q, doors)), order[y], y not in doors, x, y))
    cands = {c for c in cands if c[4] not in P}
    # A closed door can't be the vestibule (an exit line on its face erases the lock and can't be
    # crossed): the door joins this part and the exit goes on its far side.
    door_cands = set()
    for c in cands:
        size, o, nd, x, y = c
        if m.secs[y][0] >= m.secs[y][1]:
            for z in m.near[y]:
                if z != x and z in Q and z not in P and m.secs[z][1] - m.secs[z][0] >= 56:
                    door_cands.add((size, o, nd, y, z))
        else:
            door_cands.add(c)
    cands = door_cands
    last = []
    P0 = P
    for _, _, _, inner, vest in sorted(cands)[:10]:
        P = P0 | {inner}
        parts[p] = P
        good, info, k2 = repaired((inner, vest), {inner})
        if not good:
            last = last or [info]
            continue
        Q2 = connect_min(m, Q, vest, k2)
        nstart = vestibule_start(m, inner, vest, part=Q2, order=order)
        parts2 = parts[:p + 1] + [Q2] + parts[p + 2:]
        ok, rest = plan_parts(l, m, labels, nparts, order, doors, p + 1, nstart, frozenset(k2), parts2, free)
        if ok:
            return True, [info] + rest
        last = [info] + rest
    return False, last

def settle(l, m, labels, nparts, order, doors, weights, pinned=(), rounds=4):
    """Re-plan until every sector sits in a part that can reach it: sectors a part cannot reach
    move to a neighbouring part that reaches one of their neighbours (if it has room)."""
    ok, infos = plan_parts(l, m, labels, nparts, order, doors)
    for _ in range(rounds):
        if not infos or len(infos) < nparts:
            break
        reach = [inf['reach_orig'] for inf in infos]
        sizes = collections.Counter(labels.values())
        moved = 0
        for s in sorted(labels):
            p = labels[s]
            if s in pinned or s in reach[p] or s not in order:
                continue
            for q in range(nparts):
                if q != p and sizes[q] < TARGET_SECTORS and (m.near[s] & reach[q] or s in reach[q]):
                    labels[s] = q
                    sizes[p] -= 1
                    sizes[q] += 1
                    moved += 1
                    break
        if not moved:
            break
        labels = repair(m, labels, weights, nparts, pinned)
        ok2, infos2 = plan_parts(l, m, labels, nparts, order, doors)
        if not ok2:
            break
        ok, infos = ok2, infos2
    return ok, labels, infos

def mincut_labels(m, order, weights, seq, k, j, pinned_last=()):
    """2-way min-cut: seq[:k] tied to part 0, seq[-j:] (and pinned_last) tied to part 1."""
    import networkx as nx
    g = nx.DiGraph()
    for kk, c in weights.items():
        a, b = tuple(kk)
        g.add_edge(a, b, capacity=c)
        g.add_edge(b, a, capacity=c)
    g.add_nodes_from(range(len(m.secs)))
    for s in seq[:k]:
        g.add_edge('S', s)                      # no capacity = infinite
    for s in list(seq[-j:]) + list(pinned_last):
        g.add_edge(s, 'T')
    val, (A, B) = nx.minimum_cut(g, 'S', 'T')
    return val, {s: (0 if s in A else 1) for s in range(len(m.secs))}

MAP_ORDER = ['THINGS', 'LINEDEFS', 'SIDEDEFS', 'VERTEXES', 'SEGS', 'SSECTORS', 'NODES', 'SECTORS', 'REJECT', 'BLOCKMAP']


def write_pwad(path, mapname, lumps):
    """Write one map as a PWAD (for Crispy Heretic: -file path -warp e m)."""
    entries = [(mapname, b'')] + [(n, lumps[n]) for n in MAP_ORDER]
    data, dirs, off = bytearray(), bytearray(), 12
    for n, d in entries:
        dirs += struct.pack('<ii8s', off, len(d), n.encode())
        data += d
        off += len(d)
    with open(path, 'wb') as f:
        f.write(b'PWAD' + struct.pack('<ii', len(entries), off) + data + dirs)

def connect_by_progress(m, Q, start_sec, keys, cap=TARGET_SECTORS):
    """Q plus the sectors the progression model walks through (from start_sec, holding keys) to
    reach Q's sectors: each reached Q sector pulls in its discovery path."""
    r = check(m, start=start_sec, keys=keys)
    par = r['parent']
    out = set(Q)
    for s in sorted(Q & r['reach'], key=lambda s: r['order'].get(s, 0)):
        add, c = [], s
        while c in par and c != start_sec:
            c = par[c]
            if c not in out:
                add.append(c)
        if len(out) + len(add) <= cap:
            out |= set(add)
    return out

def build_part(l, m, P, exit_pair, start, keys, earlier, no_things=(), key_ahead=40):
    """Build one part on its own (same rules as plan_parts) -> (good, info)."""
    log = []
    part, secmap = make_part(l, m, P, [exit_pair] if exit_pair else [], start=start, give_keys=set(keys),
                             earlier=earlier, log=log, no_things=no_things, key_ahead=key_ahead)
    r = check(Map(part), keys=set(keys))
    st = summary(part)
    good = 'exit' in r['exits'] and st['sectors'] <= LIMIT_SECTORS and st['lines'] <= LIMIT_LINES \
        and st['verts'] <= LIMIT_VERTS
    inv = {v: k for k, v in secmap.items()}
    return good, {'sectors': set(P), 'reach_orig': {inv[s] for s in r['reach'] if s in inv},
                  'exit_pair': exit_pair, 'start': start, 'keys_in': sorted(keys), 'keys_out': sorted(r['keys']),
                  'exits': sorted(r['exits']), 'stats': st, 'reach': len(r['reach']), 'ok': good, 'log': log,
                  'lumps': part, 'jumps': len(r['jumps'])}


def top_up(l, m, full, infos):
    """Rooms the original reaches but no part does: add them (and the way there) to the latest part
    that can walk to them, re-checking that part."""
    covered = set().union(*[inf['reach_orig'] for inf in infos])
    missing = set(full['reach']) - covered
    for i in reversed(range(len(infos))):
        if not missing:
            break
        inf = infos[i]
        start_sec = m.sector_at(*inf['start'][:2]) if inf['start'] else full['start']
        r = check(m, start=start_sec, keys=set(inf['keys_in']))
        par = r['parent']
        P2 = set(inf['sectors'])
        for s in sorted(missing & r['reach'], key=lambda s: r['order'].get(s, 0)):
            add, c = {s}, s
            while c in par and c != start_sec:
                c = par[c]
                if c not in P2:
                    add.add(c)
            if len(P2 | add) <= TARGET_SECTORS and part_lines(m, P2 | add) <= TARGET_LINES:
                P2 |= add
        if P2 == set(inf['sectors']):
            continue
        earlier = set().union(*[x['sectors'] for x in infos[:i]]) if i else set()
        good, new = build_part(l, m, P2, inf['exit_pair'], inf['start'], inf['keys_in'], earlier)
        if good and set(new['keys_out']) >= set(inf['keys_out']):
            infos[i] = new
            missing -= new['reach_orig']
    return infos

def connect_min(m, Q, start_sec, keys, cap=TARGET_SECTORS, targets=None):
    """Q plus the fewest extra sectors joining start_sec to Q's reachable sectors (and `targets`),
    using the final progression state (opened doors, fired lifts) from start_sec holding keys."""
    r = check(m, start=start_sec, keys=keys)
    free, reach = r['free'], r['reach']

    def passable(a, b, fl):
        if fl & 1:
            return False
        if b in free:
            return True
        fa, ca, fb, cb = m.secs[a][0], m.secs[a][1], m.secs[b][0], m.secs[b][1]
        if a in free:
            fa, ca = fb, max(ca, cb)
        return fb - fa <= 24 and min(ca, cb) - max(fa, fb) >= 56
    adj = collections.defaultdict(set)
    for v1, v2, fl, sp, tg, s1, s2 in m.lines:
        if s2 == 0xFFFF:
            continue
        a, b = m.side_sec(s1), m.side_sec(s2)
        if a != b and a in reach and b in reach:
            if passable(a, b, fl):
                adj[a].add(b)
            if passable(b, a, fl):
                adj[b].add(a)
    for a, lst in m.gaps.items():
        for c, _ in lst:
            if a in reach and c in reach:
                adj[a].add(c)
    want = set(Q) | set(targets or ())
    dist, prev = {start_sec: 0}, {}
    dq = collections.deque([start_sec])
    while dq:
        a = dq.popleft()
        for b in adj[a]:
            nd = dist[a] + (0 if b in want else 1)
            if nd < dist.get(b, 1 << 30):
                dist[b] = nd
                prev[b] = a
                (dq.appendleft if b in want else dq.append)(b)
    out = set(Q)
    for s in sorted(want & set(dist), key=lambda s: dist[s]):
        add, c = {s}, s
        while c in prev:
            c = prev[c]
            if c not in out:
                add.add(c)
        if len(out | add) <= cap:
            out |= add
    return out

def clearance(lumps, x, y):
    """Distance from (x, y) to the nearest wall the player can't pass (one-sided or blocking)."""
    m = Map(lumps)
    best = 1e9
    for v1, v2, fl, sp, tg, s1, s2 in m.lines:
        if s2 != 0xFFFF and not fl & 1:
            continue
        (x1, y1), (x2, y2) = m.verts[v1], m.verts[v2]
        dx, dy = x2 - x1, y2 - y1
        u = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy or 1)))
        best = min(best, math.hypot(x1 + u * dx - x, y1 + u * dy - y))
    return best


def door_start(l, m, prev, inf, earlier):
    """If the previous part ends just past a door, start this part on the near side of that door
    (in the room before it, holding the keys) instead of past it, so the player opens the door
    into the fight as in the original. The near room (and, if it is only an alcove, the room behind
    it) is emptied of things (they were in the previous part). The start must have >= 24 units of
    clearance from every wall. Returns (good, info) or None if it doesn't apply or doesn't fit."""
    if not prev.get('exit_pair'):
        return None
    inner, vest = prev['exit_pair']
    if m.secs[inner][0] < m.secs[inner][1]:
        return None
    near = [x for x in m.near[inner] if x in prev['sectors'] and x != vest and x not in inf['sectors']
            and m.secs[x][1] - m.secs[x][0] >= 56]
    near.sort(key=lambda x: (x not in prev['reach_orig'], -len(m.seglist[x])))
    for x in near:
        best = None
        for v1, v2, fl, sp, tg, s1, s2 in m.lines:          # longest door face toward x
            if s2 == 0xFFFF or {m.side_sec(s1), m.side_sec(s2)} != {inner, x}:
                continue
            (x1, y1), (x2, y2) = m.verts[v1], m.verts[v2]
            ln = math.hypot(x2 - x1, y2 - y1)
            if best is None or ln > best[0]:
                best = (ln, x1, y1, x2, y2, m.side_sec(s1) == x)
        if best is None:
            continue
        ln, x1, y1, x2, y2, x_front = best
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        nx, ny = (y2 - y1) / ln, -(x2 - x1) / ln
        if not x_front:
            nx, ny = -nx, -ny
        face = int(round(math.degrees(math.atan2(-ny, -nx)) / 45.0)) * 45 % 360   # facing the door
        behind = {n for n in m.near[x] if n in prev['sectors'] and n not in (inner, vest)
                  and m.secs[n][1] - m.secs[n][0] >= 56 and abs(m.secs[n][0] - m.secs[x][0]) <= 24}
        for extra in (set(), behind):
            room = {x} | extra
            nk = len(inf['keys_in'])
            for d in (64, 72, 96, 128):
                if d < 64:
                    continue
                px, py = int(mx + nx * d), int(my + ny * d)
                if m.sector_at(px, py) not in room:
                    continue
                good, new = build_part(l, m, set(inf['sectors']) | {inner} | room, inf['exit_pair'],
                                       (px, py, face), inf['keys_in'], earlier, no_things=room, key_ahead=d - 28)
                if not good or clearance(new['lumps'], px, py) < 24:
                    continue
                if set(new['keys_out']) >= set(inf['keys_out']) and set(new['exits']) >= set(inf['exits']) \
                        and new['reach_orig'] >= inf['reach_orig']:
                    return good, new
    return None