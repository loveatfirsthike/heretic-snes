"""Can this (Heretic-format) map be finished?  A conservative reachability model.

Starting from the player start, it repeats until nothing changes:
  * walk between sectors through two-sided, non-blocking lines (step up <= 24, headroom >= 56);
    drops are one-way
  * pick up keys lying in reachable sectors
  * open manual doors (1/31, keyed 26-28/32-34) from a reachable front sector (key needed)
  * fire tagged W/S/G lines whose front (W: either) sector is reachable: the tagged sectors become
    freely passable (doors open, lifts move, floors change); stairs also free their step chain
  * teleport (39/97) from a reachable front sector to the TeleportDest in the tagged sector
  * note exits reached: 11/52 normal, 51/105 secret

It is optimistic about moving sectors (a fired sector is assumed to help, never to block) and
ignores gaps narrower than the player. It is meant to catch the split-map failure modes:
a key, switch, door or exit left on the other side of a cut.

usage: py tools/heretic/heretic_progress.py HERETIC/HERETIC1.WAD [E1M1 ...]
"""
import collections
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(__file__))

STEP, HEIGHT = 24, 56
JUMP, RUN_SPEED = 128, 16.7      # longest running jump considered (edge to edge), units per tic
KEY_THINGS = {80: 'yellow', 79: 'blue', 73: 'green'}
LOCKS = {26: 'blue', 27: 'yellow', 28: 'green', 32: 'blue', 33: 'green', 34: 'yellow'}
MANUAL_DOORS = {1, 31} | set(LOCKS)
EXIT = {11: 'exit', 52: 'exit', 51: 'secret', 105: 'secret'}
TELEPORT = {39, 97}
STAIRS = {7, 8, 106, 107}
USE_LINES = {7, 9, 11, 14, 15, 18, 20, 21, 23, 29, 41, 42, 43, 45, 49, 50, 51, 55, 60, 61, 62, 63, 64,
             65, 66, 67, 68, 69, 70, 71, 101, 102, 103, 107, 111, 112, 113, 114, 115, 116}
SHOOT_LINES = {24, 46, 47}


class Map:
    def __init__(self, l):
        self.l = l
        self.verts = [struct.unpack_from('<hh', l['VERTEXES'], i) for i in range(0, len(l['VERTEXES']), 4)]
        self.lines = [struct.unpack_from('<HHHHHHH', l['LINEDEFS'], i) for i in range(0, len(l['LINEDEFS']), 14)]
        self.sides = [struct.unpack_from('<H', l['SIDEDEFS'], i + 28)[0] for i in range(0, len(l['SIDEDEFS']), 30)]
        self.secs = [struct.unpack_from('<hh8s8sHHH', l['SECTORS'], i) for i in range(0, len(l['SECTORS']), 26)]
        self.things = [struct.unpack_from('<hhHHH', l['THINGS'], i) for i in range(0, len(l['THINGS']), 10)]
        self.near = collections.defaultdict(set)        # sectors sharing a two-sided line
        for v1, v2, fl, sp, tg, s1, s2 in self.lines:
            if s2 != 0xFFFF:
                a, b = self.sides[s1], self.sides[s2]
                self.near[a].add(b)
                self.near[b].add(a)
        # sector -> bounding line segments, and line openings (Use traces pass any opening > 0)
        self.seglist = collections.defaultdict(list)
        self.open_near = collections.defaultdict(set)
        for v1, v2, fl, sp, tg, s1, s2 in self.lines:
            seg = (self.verts[v1], self.verts[v2])
            a = self.sides[s1]
            self.seglist[a].append(seg)
            if s2 != 0xFFFF:
                b = self.sides[s2]
                self.seglist[b].append(seg)
                if min(self.secs[a][1], self.secs[b][1]) > max(self.secs[a][0], self.secs[b][0]):
                    self.open_near[a].add(b)
                    self.open_near[b].add(a)
        self._usefrom = {}
        # running jumps: a -> c across a narrow lower sector b (PC players dash over such gaps;
        # momentum carries ~80 units before the fall exceeds the step height)
        border = collections.defaultdict(list)          # b -> [(other sector, seg)]
        for v1, v2, fl, sp, tg, s1, s2 in self.lines:
            if s2 == 0xFFFF or fl & 1:
                continue
            a, b = self.sides[s1], self.sides[s2]
            seg = (self.verts[v1], self.verts[v2])
            border[a].append((b, seg))
            border[b].append((a, seg))
        # ledge edges: (upper sector, lower sector, seg) where the drop is more than a step
        ledges = []
        for b, lst in border.items():
            for a, seg in lst:
                if self.secs[a][0] - self.secs[b][0] > STEP:
                    ledges.append((a, b, seg))
        self.gaps = collections.defaultdict(set)
        mids = [((s[0][0] + s[1][0]) / 2, (s[0][1] + s[1][1]) / 2, ((s[1][0] - s[0][0]) ** 2 + (s[1][1] - s[0][1]) ** 2) ** .5)
                for _, _, s in ledges]
        for i, (a, b1, sa) in enumerate(ledges):
            fa = self.secs[a][0]
            for j, (c, b2, sc) in enumerate(ledges):
                if c == a or c in self.gaps[a] and False:
                    continue
                (x1, y1, l1), (x2, y2, l2) = mids[i], mids[j]
                if abs(x1 - x2) > JUMP + (l1 + l2) / 2 or abs(y1 - y2) > JUMP + (l1 + l2) / 2:
                    continue
                d = _seg_dist(sa[0], sa[1], sc[0], sc[1])
                if d > JUMP:
                    continue
                tics = max(0.0, d - 32) / RUN_SPEED
                drop = tics * (tics + 1) / 2
                if self.secs[c][0] <= fa - drop + STEP and \
                        min(self.secs[c][1], self.secs[b1][1]) - max(self.secs[c][0], fa) >= HEIGHT:
                    self.gaps[a].add((c, b1))
        self.by_tag = collections.defaultdict(set)
        for i, s in enumerate(self.secs):
            if s[6]:
                self.by_tag[s[6]].add(i)

    def use_from(self, li):
        """Sectors a player may stand in to Use line li: its front sector, the sectors next to it, and
        sectors up to 3 openings away whose boundary comes within 64+16 units of the line."""
        if li in self._usefrom:
            return self._usefrom[li]
        v1, v2, fl, sp, tg, s1, s2 = self.lines[li]
        f = self.sides[s1]
        res = {f} | self.near[f]
        frontier, seen = {f}, {f}
        for _ in range(3):
            nxt = set()
            for s in frontier:
                for n in self.open_near[s]:
                    if n not in seen:
                        seen.add(n)
                        nxt.add(n)
            frontier = nxt
        a, b = self.verts[v1], self.verts[v2]
        for s in seen - res:
            if any(_seg_dist(a, b, p, q) <= 80 for p, q in self.seglist[s]):
                res.add(s)
        self._usefrom[li] = res
        return res

    def side_sec(self, sd):
        return None if sd == 0xFFFF else self.sides[sd]

    def sector_at(self, x, y):
        """Sector containing a point: the map's own BSP when it has nodes, else a ray cast."""
        if self.l.get('NODES'):
            from nodecheck import bsp_sector
            return bsp_sector(self.l, x, y)
        best, bs = None, None
        for v1, v2, _, _, _, s1, s2 in self.lines:
            (x1, y1), (x2, y2) = self.verts[v1], self.verts[v2]
            if (y1 > y) == (y2 > y):
                continue
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if xi <= x or (best is not None and xi >= best):
                continue
            best = xi
            right = (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1) < 0
            bs = self.side_sec(s1 if right else s2)
        return bs

    def stair_chain(self, sec):
        """Doom stair builder: follow lines whose front sector is the current step to a back sector
        with the same floor flat."""
        chain, cur = [sec], sec
        for _ in range(64):
            nxt = None
            for v1, v2, fl, sp, tg, s1, s2 in self.lines:
                if s2 == 0xFFFF or self.side_sec(s1) != cur:
                    continue
                b = self.side_sec(s2)
                if b not in chain and self.secs[b][2] == self.secs[sec][2]:
                    nxt = b
                    break
            if nxt is None:
                break
            chain.append(nxt)
            cur = nxt
        return chain


def _pt_seg(p, a, b):
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    L = dx * dx + dy * dy
    t = 0 if L == 0 else max(0, min(1, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L))
    return ((ax + t * dx - p[0]) ** 2 + (ay + t * dy - p[1]) ** 2) ** 0.5


def _seg_dist(a, b, c, d):
    return min(_pt_seg(a, c, d), _pt_seg(b, c, d), _pt_seg(c, a, b), _pt_seg(d, a, b))


def thing_ok(flags, skill_bit):
    return (flags & skill_bit) and not (flags & 16)


def check(m, start=None, keys=(), skill_bit=4, extra_free=(), jumps_allowed=None, blocked=()):
    """Returns a dict: reach (sectors), keys, exits (set of 'exit'/'secret'), fired tags, opened doors."""
    if start is None:
        p1 = next(t for t in m.things if t[3] == 1)
        start = m.sector_at(p1[0], p1[1])
    keys = set(keys)
    blocked = set(blocked)
    free = set(extra_free)           # sectors whose heights no longer matter (opened/fired)
    fired, exits, jumps = set(), set(), set()
    reach = {start}
    order = {start: 0}
    parent = {}
    events = []
    rnd = 0
    tele_dest = {}
    for x, y, a, t, f in m.things:
        if t == 14:
            s = m.sector_at(x, y)
            if s is not None:
                tele_dest.setdefault(m.secs[s][6], s)
    boss_secs = {m.sector_at(x, y) for x, y, a, t, f in m.things if t == 6 and thing_ok(f, skill_bit)}
    key_secs = [(KEY_THINGS[t], m.sector_at(x, y)) for x, y, a, t, f in m.things
                if t in KEY_THINGS and thing_ok(f, skill_bit)]

    def passable(a, b, fl):
        if fl & 1:
            return False
        if b in free:
            return True
        fa, ca = m.secs[a][0], m.secs[a][1]
        fb, cb = m.secs[b][0], m.secs[b][1]
        if a in free:                # a moving floor (lift, stairs) can line up with the neighbour
            fa, ca = fb, max(ca, cb)
        return fb - fa <= STEP and min(ca, cb) - max(fa, fb) >= HEIGHT

    changed = True
    while changed:
        changed = False
        rnd += 1
        # flood
        todo = list(reach)
        while todo:
            a = todo.pop()
            for v1, v2, fl, sp, tg, s1, s2 in m.lines:
                if s2 == 0xFFFF:
                    continue
                f, b = m.side_sec(s1), m.side_sec(s2)
                for x, y in ((f, b), (b, f)):
                    if x == a and y not in reach and y not in blocked and passable(x, y, fl):
                        reach.add(y)
                        parent[y] = x
                        order[y] = rnd
                        todo.append(y)
            for c, b in m.gaps.get(a, ()):
                if c not in reach and c not in blocked and (jumps_allowed is None or (a, c) in jumps_allowed):
                    reach.add(c)
                    parent[c] = a
                    order[c] = rnd
                    todo.append(c)
                    jumps.add((a, c, b))
        # E1M8: the engine fires tag 666 when the bosses (Iron Lich -> Baron slot) all die
        if 666 not in fired and any(s in reach for s in boss_secs):
            fired.add(666); changed = True
            for s in m.by_tag.get(666, ()):
                free.add(s)
        for k, s in key_secs:
            if s in reach and k not in keys:
                keys.add(k)
                events.append((rnd, 'key ' + k))
                changed = True
        for li, (v1, v2, fl, sp, tg, s1, s2) in enumerate(m.lines):
            if not sp:
                continue
            f, b = m.side_sec(s1), m.side_sec(s2)
            front_ok = f in reach
            if sp in MANUAL_DOORS and b is not None:
                if (front_ok or b in reach) and (sp not in LOCKS or LOCKS[sp] in keys):
                    for d in (b, f):
                        if d not in free and (d == b or m.secs[d][0] >= m.secs[d][1]):
                            free.add(d)
                            changed = True
                    if b not in reach and b not in blocked and front_ok:
                        reach.add(b); order[b] = rnd; parent[b] = f; changed = True
                continue
            walk_ok = front_ok and b is not None and b in reach        # walk lines fire when crossed
            # switches are pressed from up to 64 units away: often from the room next to a recess
            use_ok = bool(m.use_from(li) & reach)
            act = use_ok if (sp in USE_LINES or sp in SHOOT_LINES) else walk_ok
            if not act:
                continue
            if sp in EXIT:
                if EXIT[sp] not in exits:
                    exits.add(EXIT[sp]); changed = True
                continue
            if sp in TELEPORT:
                d = tele_dest.get(tg)
                if d is not None and d not in reach and d not in blocked:
                    reach.add(d); order[d] = rnd; parent[d] = next(iter(m.use_from(li) & reach), f); changed = True
                continue
            if tg and tg not in fired:
                fired.add(tg)
                changed = True
                for s in m.by_tag.get(tg, ()):
                    for c in (m.stair_chain(s) if sp in STAIRS else [s]):
                        free.add(c)
    return {'reach': reach, 'keys': keys, 'exits': exits, 'fired': fired, 'free': free, 'start': start,
            'jumps': jumps, 'order': order, 'events': events, 'parent': parent}


def essential_jumps(m, goal_keys, goal_exits, **kw):
    """Smallest set of running jumps (greedy) still giving every goal key and exit."""
    full = check(m, **kw)
    need = set((a, c) for a, c, b in full['jumps'])

    def ok(allowed):
        r = check(m, jumps_allowed=allowed, **kw)
        return goal_keys <= r['keys'] and goal_exits <= r['exits']
    if not ok(need):
        return None
    for j in sorted(need):
        if ok(need - {j}):
            need.discard(j)
    return need


def load_maps(wad):
    from heretic_convert import read_wad, is_map_marker, MAP_LUMPS
    _, lumps = read_wad(wad)
    maps, cur = {}, None
    for n, d in lumps:
        if is_map_marker(n):
            cur = n; maps[n] = {}
        elif cur and n in MAP_LUMPS:
            maps[cur][n] = d
        else:
            cur = None
    return maps


def main():
    maps = load_maps(sys.argv[1])
    names = sys.argv[2:] or sorted(k for k in maps if k.startswith('E1'))
    for n in names:
        m = Map(maps[n])
        for skill, bit in (('easy', 1), ('hard', 4)):
            r = check(m, skill_bit=bit)
            allkeys = {KEY_THINGS[t] for x, y, a, t, f in m.things if t in KEY_THINGS}
            print(f'{n} {skill}: reach {len(r["reach"])}/{len(m.secs)} sectors, keys {sorted(r["keys"])} '
                  f'of {sorted(allkeys)}, exits {sorted(r["exits"]) or "NONE"}, running jumps {len(r["jumps"])}')


if __name__ == '__main__':
    main()
