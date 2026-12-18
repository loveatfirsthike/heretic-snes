"""Heretic (HERETIC1.WAD, Episode 1) -> Doom-format data for the DOOM-FX
(SNES Reality Engine) toolchain.

Outputs
  --wad FILE        Doom-format WAD in DOOM.WAD lump order (edit/test in
                    Doom Builder or any Doom port; feed to RIPDOOM -R)
  --doomdata DIR    the DOOMDATA: tree RIPDOOM reads directly
                    (LEVELS/E1Mx/<lumps>, PALETTES/, MISC/)
  --report FILE     per-map conversion + engine-limit report (markdown)

Every table below targets what the Reality Engine actually implements
(see notes/ENGINE_NOTES.md):
  * THINGS   -> only Doom types in RIPDOOM's WADtoRLOBJECTNUMS table
  * LINEDEFS -> only types with handlers in rluse2.a/_RLUseCode and
               rlmove7.a/_RLTriggerCode (RIPDOOM's flag table stops at 109)
  * SECTORS  -> Doom sector types
"""
import argparse
import collections
import os
import struct
import sys

# --------------------------------------------------------------------------
# THINGS.  Heretic doomednum -> (Doom doomednum or None, Heretic name)
# Monster slots are chosen by behaviour; sprites are replaced later.
# --------------------------------------------------------------------------
THINGS = {
    # starts / markers
    1: (1, 'Player1Start'), 2: (2, 'Player2Start'), 3: (3, 'Player3Start'),
    4: (4, 'Player4Start'), 11: (11, 'DeathmatchStart'), 14: (14, 'TeleportDest'),
    56: (None, "D'Sparil teleport spot"),
    # monsters
    66: (3006, 'Gargoyle'),             # flying melee          -> LostSoul slot
    5: (3005, 'Fire Gargoyle'),         # flying fireball       -> Cacodemon slot
    68: (3002, 'Golem'),                # melee walker          -> Demon slot
    45: (58, 'Golem Ghost'),            # invisible melee       -> Spectre
    69: (3001, 'Nitrogolem'),           # ranged walker         -> Imp slot
    46: (3001, 'Nitrogolem Ghost'),
    64: (9, 'Undead Warrior'),          # ranged walker         -> Sergeant slot
    65: (9, 'Undead Warrior Ghost'),
    15: (3004, "Disciple of D'Sparil"), # ranged                -> Soldier slot
    6: (3003, 'Iron Lich'),             # E1M8 boss: engine fires tag 666 on Baron deaths
    9: (16, 'Maulotaur'),               # (not in E1)
    7: (None, "D'Sparil"), 70: (None, 'Weredragon'), 90: (None, 'Sabreclaw'),
    92: (None, 'Ophidian'),
    # weapons
    2005: (2005, 'Gauntlets'), 2001: (2001, 'Ethereal Crossbow'),
    53: (2002, 'Dragon Claw'), 2004: (2004, 'Hellstaff'),
    2003: (2003, 'Phoenix Rod'), 2002: (2006, 'Firemace spot'),
    # ammo (Doom shares bullets between pistol and chaingun)
    10: (2007, 'Wand Crystal'), 12: (2048, 'Crystal Geode'),
    18: (2008, 'Ethereal Arrows'), 19: (2049, 'Quiver of Arrows'),
    54: (2007, 'Claw Orb'), 55: (2048, 'Energy Orb'),
    20: (2047, 'Lesser Runes'), 21: (17, 'Greater Runes'),
    22: (2010, 'Flame Orb'), 23: (2046, 'Inferno Orb'),
    13: (2047, 'Mace Spheres'), 16: (17, 'Pile of Mace Spheres'),
    8: (8, 'Bag of Holding'),
    # health / armour
    81: (2011, 'Crystal Vial'),         # +10
    82: (2012, 'Quartz Flask'),         # +25
    32: (2013, 'Mystic Urn'),           # full health
    85: (2018, 'Silver Shield'), 31: (2019, 'Enchanted Shield'),
    # keys (green -> red keycard: Heretic doors 28/33 are Doom's red doors)
    80: (6, 'Yellow Key'), 79: (5, 'Blue Key'), 73: (13, 'Green Key'),
    # artifacts (no flight / morphing / inventory in this conversion)
    75: (2024, 'Shadowsphere'), 84: (2022, 'Ring of Invincibility'),
    35: (2026, 'Map Scroll'), 33: (2045, 'Torch'),
    86: (2023, 'Tome of Power'),        # -> Berserk slot (full health)
    83: (2015, 'Wings of Wrath'),       # -> armour bonus
    30: (2014, 'Morph Ovum'),           # -> health bonus
    34: (2014, 'Time Bomb'),
    36: (2015, 'Chaos Device'),
    # decorations (RL object slot in brackets; solid flag comes from the slot)
    2035: (2035, 'Pod'),                # [70] explodes like a barrel
    43: (None, 'Pod Generator'),
    44: (2028, 'Barrel'),               # [71] solid
    27: (44, 'Serpent Torch'),          # [81] solid
    76: (57, 'Fire Brazier'),           # [84] solid
    50: (42, 'Wall Torch'),             # [79] animated; image lifted off the floor
    28: (None, 'Chandelier'),           # hangs from the ceiling: engine draws props on the floor
    29: (30, 'Small Pillar'),           # [76] solid
    47: (30, 'Brown Pillar'),
    37: (47, 'Small Stalagmite'),       # [82] solid
    38: (43, 'Large Stalagmite'),       # [80] solid
    39: (None, 'Small Stalactite'), 40: (None, 'Large Stalactite'),   # ceiling
    48: (None, 'Moss 1'), 49: (None, 'Moss 2'), 51: (None, 'Hanging Corpse'),
    17: (None, 'Hanging Skull 70'), 24: (None, 'Hanging Skull 60'),   # ceiling
    25: (None, 'Hanging Skull 45'), 26: (None, 'Hanging Skull 35'),
    94: (48, 'Blue Key Statue'), 95: (48, 'Green Key Statue'),   # [83] solid
    96: (48, 'Yellow Key Statue'),
    74: (None, 'Teleport Glitter'), 52: (None, 'Exit Glitter'),   # particle effect, no slot
    87: (None, 'Volcano'),
    41: (None, 'Waterfall sound'), 42: (None, 'Wind sound'),
}
for _n in range(1200, 1210):
    THINGS[_n] = (None, f'Ambient sound {_n - 1200}')

# Doom types RIPDOOM knows (WADtoRLOBJECTNUMS) - anything else is discarded.
RIPDOOM_THINGS = {1, 2, 3, 4, 11, 14, 3004, 9, 3001, 3002, 58, 3005, 3006, 3003,
                  16, 7, 2001, 2005, 2002, 2003, 2004, 2006, 13, 5, 6, 38, 39, 40,
                  8, 2007, 2048, 2008, 2049, 2010, 2046, 2047, 17, 2011, 2012, 2014,
                  2015, 2018, 2019, 2013, 2022, 2023, 2024, 2025, 2026, 2045, 2035,
                  2028, 10, 12, 15, 18, 19, 20, 21, 27, 28, 30, 31, 32, 33, 34, 35,
                  36, 37, 42, 43, 44, 45, 46, 47, 48, 54, 55, 56, 57}
MONSTER_DOOM = {3004, 9, 3001, 3002, 58, 3005, 3006, 3003, 16, 7}

# --------------------------------------------------------------------------
# LINEDEF types.  Engine handlers (DOOM-FX source):
USE_TYPES = {1, 7, 9, 11, 14, 18, 20, 21, 23, 26, 27, 28, 29, 31, 32, 33, 34,
             42, 51, 61, 62, 63, 70, 102, 103}
WALK_TYPES = {2, 3, 5, 8, 10, 13, 16, 19, 22, 30, 35, 36, 37, 38, 39, 52, 56,
              58, 59, 73, 74, 75, 77, 82, 86, 87, 88, 89, 90, 91, 97, 98}
SCROLL_TYPES = {48}           # texture scroll (handled by the renderer, no trigger)
ENGINE_LINE_TYPES = USE_TYPES | WALK_TYPES | SCROLL_TYPES
# Heretic -> Doom where Heretic differs or the engine lacks the exact type.
LINE_MAP = {
    6: 77,     # W1 fast crush&raise       -> WR fast crush (engine has no W1 crusher)
    25: 73,    # W1 slow crush&raise       -> WR slow crush
    12: 13,    # W1 light to max neighbour -> W1 light 255
    17: 0,     # W1 strobe lights          -> (none)
    53: 87,    # W1 perpetual platform     -> WR perpetual platform
    71: 102,   # S1 lower floor turbo      -> S1 lower floor to highest
    100: 90,   # WR raise door turbo       -> WR door open/close (Heretic 100 is NOT stairs)
    106: 8,    # W1 stairs 16              -> W1 stairs (16-unit steps: heretic_stairs.py flags them)
    107: 7,    # S1 stairs 16              -> S1 stairs (ditto)
    105: 105,  # W1 secret exit: kept; needs engine + RIPDOOM patch (see notes)
}
# Heretic 26/27/28 (blue/yellow/green DR) and 32/33/34 (blue/green/yellow D1)
# line up with Doom's blue/yellow/red because the green key becomes the red card.

# --------------------------------------------------------------------------
# SECTOR types.  Heretic -> Doom
SECTOR_MAP = {
    0: 0, 1: 1, 2: 2, 3: 3, 8: 8, 9: 9, 10: 10, 12: 12, 13: 13, 14: 14,
    4: 7,      # scroll east + lava damage -> 5% damage
    5: 7,      # wimpy lava (5)            -> 5% damage
    7: 7,      # sludge (4)                -> 5% damage
    16: 5,     # hefty lava (8)            -> 10% damage
    15: 0,     # ice
}
# 20-24 scroll, 25-39 currents, 40-51 wind -> 0 (default)

# Per-map thing moves for the SNES engine: its obstacles are 48 wide (rlobjects.i oddObstacle),
# Heretic's barrels 24, so some tight gaps close. (x, y) -> (new x, new y).
THING_MOVES = {
    # E1M1 secret (crystal vial + wall at x=480): bottom barrel row blocked the gap under it.
    'E1M1': {(384, -944): (384, -928), (416, -944): (416, -928), (448, -944): (448, -928)},
}

MAP_LUMPS = ('THINGS', 'LINEDEFS', 'SIDEDEFS', 'VERTEXES', 'SEGS', 'SSECTORS',
             'NODES', 'SECTORS', 'REJECT', 'BLOCKMAP')
# Runtime limits of the engine (rle.i; tables live in 64KB Super FX RAM).
# RIPDOOM's own checks (ripdoom.i: 250 fixed / 180 movable) are looser.
LIMITS = {'sectors': 205, 'lines': 1118, 'vertexes': 1056,
          'fixed': 180,      # per skill, single player
          'movable': 100}    # per skill; projectiles share this pool
MONSTER_BUDGET = 80          # leave room in the movable pool for projectiles
SKILLS = {'ITYTD/HNTR': 1, 'HMP': 2, 'UV/NM': 4}


# --------------------------------------------------------------------------
def read_wad(path):
    data = open(path, 'rb').read()
    ident, n, off = struct.unpack_from('<4sII', data, 0)
    lumps = []
    for i in range(n):
        pos, size, name = struct.unpack_from('<II8s', data, off + 16 * i)
        lumps.append((name.rstrip(b'\0').decode('ascii', 'replace'), data[pos:pos + size]))
    return ident, lumps


def write_wad(path, ident, lumps):
    blob, dirs = bytearray(), bytearray()
    for name, content in lumps:
        dirs += struct.pack('<II8s', 12 + len(blob), len(content), name.encode('ascii')[:8])
        blob += content
    with open(path, 'wb') as f:
        f.write(struct.pack('<4sII', ident, len(lumps), 12 + len(blob)))
        f.write(blob)
        f.write(dirs)


def is_map_marker(name):
    return len(name) == 4 and name[0] == 'E' and name[2] == 'M' and name[1].isdigit() and name[3].isdigit()


# --------------------------------------------------------------------------
def name_of(typ):
    e = THINGS.get(typ)
    return e[1] if e else f'unknown #{typ}'


def convert_things(raw, stats, moves=None):
    out = bytearray()
    mace = []
    for i in range(0, len(raw), 10):
        x, y, ang, typ, flags = struct.unpack_from('<hhHHH', raw, i)
        if moves and (x, y) in moves:
            x, y = moves[(x, y)]
            stats['moved'][name_of(typ)] += 1
        entry = THINGS.get(typ)
        name = entry[1] if entry else f'unknown #{typ}'
        new = entry[0] if entry else None
        if typ == 2002:                      # Heretic spawns the Firemace at ONE random spot
            mace.append((x, y, ang, flags))
            continue
        if new is None or new not in RIPDOOM_THINGS:
            stats['dropped'][name] += 1
            continue
        stats['kept'][name] += 1
        out += struct.pack('<hhHHH', x, y, ang, new, flags & 0x1F)
    if mace:
        # deterministic pick: the spot nearest the centroid of all spots
        cx = sum(m[0] for m in mace) / len(mace)
        cy = sum(m[1] for m in mace) / len(mace)
        x, y, ang, flags = min(mace, key=lambda m: (m[0] - cx) ** 2 + (m[1] - cy) ** 2)
        out += struct.pack('<hhHHH', x, y, ang, 2006, (flags | 7) & 0x1F)
        stats['kept']['Firemace (1 of %d spots)' % len(mace)] += 1
    return bytes(out)


def convert_linedefs(raw, stats):
    out = bytearray()
    for i in range(0, len(raw), 14):
        v1, v2, flags, special, tag, s1, s2 = struct.unpack_from('<HHHHHHH', raw, i)
        new = LINE_MAP.get(special, special)
        if new and new not in ENGINE_LINE_TYPES and new != 105:
            stats['line_unsupported'][special] += 1
            new = 0
        if new != special:
            stats['line_changed'][(special, new)] += 1
        flags &= 0x01FF                      # only vanilla Doom flag bits
        out += struct.pack('<HHHHHHH', v1, v2, flags, new, tag, s1, s2)
    return bytes(out)


def strip_masked_midtextures(linedefs, sidedefs, masked, stats):
    """The engine draws middle textures as solid walls: remove see-through ones
    (webs, chains...) from two-sided lines."""
    sd = bytearray(sidedefs)
    for i in range(0, len(linedefs), 14):
        s1, s2 = struct.unpack_from('<HH', linedefs, i + 10)
        if s1 == 0xFFFF or s2 == 0xFFFF:
            continue
        for s in (s1, s2):
            o = s * 30 + 20
            name = sd[o:o + 8].rstrip(b'\0').decode('ascii', 'replace').upper()
            if name in masked:
                sd[o:o + 8] = b'-'.ljust(8, b'\0')
                stats['midtex_removed'][name] += 1
    return bytes(sd)


def convert_sectors(raw, stats):
    out = bytearray(raw)
    for i in range(0, len(raw), 26):
        special = struct.unpack_from('<H', raw, i + 22)[0]
        new = SECTOR_MAP.get(special, 0)
        if new != special:
            stats['sector_changed'][(special, new)] += 1
        struct.pack_into('<H', out, i + 22, new)
    return bytes(out)


# --------------------------------------------------------------------------
def merge_estimate(m):
    """Sectors left if adjacent sectors with identical floor/ceiling heights,
    flats and (quantised) light, no tag and no special, are merged through
    2-sided lines without specials.  A feasibility estimate for the
    sector-reduction pass (nodes must be rebuilt after a real merge)."""
    secs = [struct.unpack_from('<hh8s8sHHH', m['SECTORS'], i) for i in range(0, len(m['SECTORS']), 26)]
    sides = [struct.unpack_from('<hh8s8s8sH', m['SIDEDEFS'], i)[5] for i in range(0, len(m['SIDEDEFS']), 30)]
    parent = list(range(len(secs)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def key(s, lq):
        fh, ch, ft, ct, light, special, tag = s
        return (fh, ch, ft, ct, light // lq, special, tag)

    res = {}
    for lq in (16, 64):
        parent[:] = range(len(secs))
        for i in range(0, len(m['LINEDEFS']), 14):
            v1, v2, flags, special, tag, s1, s2 = struct.unpack_from('<HHHHHHH', m['LINEDEFS'], i)
            if s2 == 0xFFFF or special:
                continue
            a, b = sides[s1], sides[s2]
            if a == b:
                continue
            sa, sb = secs[a], secs[b]
            if sa[5] or sa[6] or sb[5] or sb[6]:
                continue
            if key(sa, lq) == key(sb, lq):
                parent[find(a)] = find(b)
        res[lq] = len({find(i) for i in range(len(secs))})
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('wad', help='HERETIC1.WAD')
    ap.add_argument('--wad', dest='out_wad')
    ap.add_argument('--doomdata')
    ap.add_argument('--report')
    ap.add_argument('--maps', default='E1M1,E1M2,E1M3,E1M4,E1M5,E1M6,E1M7,E1M8,E1M9')
    ap.add_argument('--proxy-art', metavar='DOOM.WAD',
                    help='geometry milestone: rename Heretic textures/flats to nearest Doom ones '
                         'present in the ROM (needs --texturelist and --floorlist)')
    ap.add_argument('--texturelist')
    ap.add_argument('--floorlist')
    a = ap.parse_args()
    wanted = a.maps.split(',')

    _, lumps = read_wad(a.wad)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from heretic_art import Wad, masked_textures
    masked = masked_textures(Wad(a.wad))
    proxy = None
    if a.proxy_art:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from proxy_art import ProxyArt
        proxy = ProxyArt(open(a.wad, 'rb').read(), open(a.proxy_art, 'rb').read(),
                         open(a.texturelist, 'rb').read().decode('latin-1'),
                         open(a.floorlist, 'rb').read().decode('latin-1'))
    maps, cur = collections.OrderedDict(), None
    for n, d in lumps:
        if is_map_marker(n):
            cur = n
            maps[n] = {}
        elif cur and n in MAP_LUMPS:
            maps[cur][n] = d
        else:
            cur = None

    report = ['# Heretic E1 -> DOOM-FX conversion report', '',
              '| Map | Sectors | ~merge (light/16) | ~merge (light/64) | Lines | Verts | Monsters E/M/H | Items+decor E/M/H | Status |',
              '|---|---|---|---|---|---|---|---|---|']
    details = []
    converted = collections.OrderedDict()
    for mapname in wanted:
        m = maps[mapname]
        stats = {k: collections.Counter() for k in ('kept', 'dropped', 'moved', 'line_changed', 'line_unsupported', 'sector_changed', 'midtex_removed')}
        out = dict(m)
        out['THINGS'] = convert_things(m['THINGS'], stats, THING_MOVES.get(mapname))
        out['LINEDEFS'] = convert_linedefs(m['LINEDEFS'], stats)
        out['SECTORS'] = convert_sectors(m['SECTORS'], stats)
        out['SIDEDEFS'] = strip_masked_midtextures(out['LINEDEFS'], m['SIDEDEFS'], masked, stats)
        if proxy:
            proxy.apply(out)
        converted[mapname] = out
        nsec = len(m['SECTORS']) // 26
        nlin = len(m['LINEDEFS']) // 14
        nvtx = len(m['VERTEXES']) // 4
        est = merge_estimate(m)
        mov = {s: 0 for s in SKILLS}
        fixed = {s: 0 for s in SKILLS}
        for i in range(0, len(out['THINGS']), 10):
            t, fl = struct.unpack_from('<HH', out['THINGS'], i + 6)
            if t in (1, 2, 3, 4, 11, 14) or fl & 16:      # starts / multiplayer-only
                continue
            for s, bit in SKILLS.items():
                if fl & bit:
                    (mov if t in MONSTER_DOOM else fixed)[s] += 1
        mmax, fmax = max(mov.values()), max(fixed.values())
        probs = []
        for k, v in (('sectors', nsec), ('lines', nlin), ('vertexes', nvtx)):
            if v > LIMITS[k]:
                probs.append(f'{k} {v}>{LIMITS[k]}')
        if mmax > MONSTER_BUDGET:
            probs.append(f'monsters {mmax}>{MONSTER_BUDGET}')
        if fmax > LIMITS['fixed']:
            probs.append(f'objects {fmax}>{LIMITS["fixed"]}')
        report.append(f'| {mapname} | {nsec} | {est[16]} | {est[64]} | {nlin} | {nvtx} | '
                      f'{"/".join(str(mov[s]) for s in SKILLS)} | {"/".join(str(fixed[s]) for s in SKILLS)} | '
                      f'{"OK" if not probs else "**" + ", ".join(probs) + "**"} |')
        d = [f'## {mapname}', '']
        d.append('Kept: ' + ', '.join(f'{k} x{v}' for k, v in sorted(stats['kept'].items())))
        if stats['dropped']:
            d.append('')
            d.append('Dropped: ' + ', '.join(f'{k} x{v}' for k, v in sorted(stats['dropped'].items())))
        if stats['moved']:
            d.append('')
            d.append('Moved for SNES collision: ' + ', '.join(f'{k} x{v}' for k, v in sorted(stats['moved'].items())))
        if stats['line_changed']:
            d.append('')
            d.append('Line types changed: ' + ', '.join(f'{o}->{n} x{c}' for (o, n), c in sorted(stats['line_changed'].items())))
        if stats['sector_changed']:
            d.append('')
            d.append('Sector types changed: ' + ', '.join(f'{o}->{n} x{c}' for (o, n), c in sorted(stats['sector_changed'].items())))
        if stats['midtex_removed']:
            d.append('')
            d.append('See-through middle textures removed: ' + ', '.join(f'{k} x{v}' for k, v in sorted(stats['midtex_removed'].items())))
        details += d + ['']
    report += ['', f'Limits (rle.i): sectors {LIMITS["sectors"]}, lines {LIMITS["lines"]}, '
               f'vertexes {LIMITS["vertexes"]}, fixed objects {LIMITS["fixed"]}, movable {LIMITS["movable"]} '
               f'(monster budget {MONSTER_BUDGET} leaves room for projectiles).',
               'Monsters / Items columns are single-player counts per skill: easy / medium / hard.',
               'Merge columns estimate sectors left after merging identical neighbours.', ''] + details
    if proxy:
        report += ['## Proxy art (temporary Doom stand-ins)', '',
                   'Walls: ' + ', '.join(f'{k}->{v}' for k, v in sorted(proxy.tex_map.items())), '',
                   'Flats: ' + ', '.join(f'{k}->{v}' for k, v in sorted(proxy.flat_map.items())), '']

    # ---- Doom-ordered WAD -------------------------------------------------
    by_name = {}
    for n, d in lumps:
        by_name.setdefault(n, d)
    header = [('PLAYPAL', by_name['PLAYPAL']), ('COLORMAP', by_name['COLORMAP']),
              ('ENDOOM', by_name.get('ENDTEXT', b''))]
    maplumps = []
    for mapname, m in converted.items():
        maplumps.append((mapname, b''))
        for ln in MAP_LUMPS:
            maplumps.append((ln, m[ln]))
    textures = [('TEXTURE1', by_name['TEXTURE1']), ('TEXTURE2', struct.pack('<I', 0)),
                ('PNAMES', by_name['PNAMES'])]
    used = {'PLAYPAL', 'COLORMAP', 'ENDTEXT', 'TEXTURE1', 'TEXTURE2', 'PNAMES'}
    rest, skip = [], False
    for n, d in lumps:                     # everything else, maps removed
        if is_map_marker(n):
            skip = True
            continue
        if skip and n in MAP_LUMPS:
            continue
        skip = False
        if n in used or n.startswith('DEMO'):
            continue
        rest.append((n, d))
    allout = header + maplumps + textures + rest

    if a.out_wad:
        os.makedirs(os.path.dirname(os.path.abspath(a.out_wad)), exist_ok=True)
        write_wad(a.out_wad, b'IWAD', allout)
        print('wrote', a.out_wad, len(allout), 'lumps')

    if a.doomdata:
        def put(rel, data):
            p = os.path.join(a.doomdata, *rel.split('/'))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, 'wb') as f:
                f.write(data)
        put('PALETTES/PLAYPAL', by_name['PLAYPAL'])
        put('PALETTES/COLORMAP', by_name['COLORMAP'])
        for n, d in textures:
            put('MISC/' + n, d)
        for mapname, m in converted.items():
            for ln in MAP_LUMPS:
                put(f'LEVELS/{mapname}/{ln}', m[ln])
        print('wrote DOOMDATA tree', a.doomdata)

    text = '\n'.join(report) + '\n'
    if a.report:
        with open(a.report, 'w', encoding='utf-8') as f:
            f.write(text)
        print('wrote', a.report)
    else:
        print(text)


if __name__ == '__main__':
    sys.exit(main())
