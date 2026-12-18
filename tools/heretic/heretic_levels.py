"""Lay Heretic Episode 1 (with its split maps) out over the engine's level slots and convert them.

The engine has 27 level slots (E1M1..E3M9). Heretic E1 becomes 16 levels: whole maps plus the parts
made by heretic_splitbuild.py (build/heretic/splits/<map>/<map>_partN/). Parts go into slots in play
order, so slots past E1M9 (E2M1..E2M7) hold the rest of Episode 1; the patched rage.a/score.a/rllevels.a
read the tables below (see --asm) to treat all 16 slots as one episode.

  py tools/heretic/heretic_levels.py --wad HERETIC/HERETIC1.WAD --fx heretic-fx [--slotwad out.wad]
        [--report build/heretic/levels_report.md] [--asm]

Writes heretic-fx/HD2/DOOM/1.666/WAD.DATA/LEVELS/<slot>/<lumps> (Doom-converted, for RIPDOOM),
the slot WAD (Heretic format, for heretic_stairs.py) and, with --asm, prints the slot tables.
"""
import argparse
import collections
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import heretic_convert as hc                     # noqa: E402

SPLITS = os.path.join('build', 'heretic', 'splits')
SLOT_NAMES = [f'E{e}M{m}' for e in (1, 2, 3) for m in range(1, 10)]
SPLIT_DIRS = {'E1M4': 'E1M4_3'}          # E1M4's approved plan is the 3-part one

# (map, part or None, automap name). Play order; slot = index.
LEVELS = [
    ('E1M1', None, 'THE DOCKS'),
    ('E1M2', 1, 'THE DUNGEONS PT.1'),
    ('E1M2', 2, 'THE DUNGEONS PT.2'),
    ('E1M3', None, 'THE GATEHOUSE'),
    ('E1M4', 1, 'THE GUARD TOWER PT.1'),
    ('E1M4', 2, 'THE GUARD TOWER PT.2'),
    ('E1M4', 3, 'THE GUARD TOWER PT.3'),
    ('E1M5', 1, 'THE CITADEL PT.1'),
    ('E1M5', 2, 'THE CITADEL PT.2'),
    ('E1M5', 3, 'THE CITADEL PT.3'),
    ('E1M6', 1, 'THE CATHEDRAL PT.1'),
    ('E1M6', 2, 'THE CATHEDRAL PT.2'),
    ('E1M7', 1, 'THE CRYPTS PT.1'),
    ('E1M7', 2, 'THE CRYPTS PT.2'),
    ('E1M8', None, "HELL'S MAW"),
    ('E1M9', None, 'THE GRAVEYARD'),
]
SECRET_FROM, SECRET_TO = 'E1M6', 'E1M9'        # E1M6's secret exit -> E1M9 -> E1M7
END_MAP = 'E1M8'
GAME_OVER = 27


def slot_of(mapname, part=1):
    for i, (m, p, _) in enumerate(LEVELS):
        if m == mapname and (p is None or p == part):
            return i
    raise KeyError(mapname)


def first_slot(mapname):
    return slot_of(mapname, 1)


def tables():
    """Per-slot tables for the patched engine (lists of 27)."""
    order = []                                   # maps in normal play order
    for m, _, _ in LEVELS:
        if m not in order and m != SECRET_TO:
            order.append(m)
    nxt, sec, cont, splat_prev = [GAME_OVER] * 27, [GAME_OVER] * 27, [0] * 27, [0xFF] * 27
    for i, (m, p, _) in enumerate(LEVELS):
        last_part = i + 1 >= len(LEVELS) or LEVELS[i + 1][0] != m
        cont[i] = 1 if p and p > 1 else 0
        if not last_part:
            nxt[i] = i + 1
        elif m == END_MAP:
            nxt[i] = GAME_OVER
        elif m == SECRET_TO:
            nxt[i] = first_slot(order[order.index(SECRET_FROM) + 1])
        else:
            nxt[i] = first_slot(order[order.index(m) + 1])
        sec[i] = first_slot(SECRET_TO) if m == SECRET_FROM else nxt[i]
    # intermission splat chain: from a map's first slot, back through the maps finished before it
    for i, (m, p, _) in enumerate(LEVELS):
        if m == SECRET_TO:
            splat_prev[i] = first_slot(SECRET_FROM)
        elif order.index(m) == 0:
            splat_prev[i] = 0xFF
        else:
            prev = order[order.index(m) - 1]
            if prev == SECRET_FROM:                 # E1M7 follows E1M6, or E1M9 when the secret was found
                splat_prev[i] = 0x80 | first_slot(SECRET_TO)
            else:
                splat_prev[i] = first_slot(prev)
    return nxt, sec, cont, splat_prev


def level_lumps(m, p, maps):
    if p is None:
        return maps[m]
    d = os.path.join(SPLITS, SPLIT_DIRS.get(m, m), f'{m}_part{p}')
    return {ln: open(os.path.join(d, ln), 'rb').read() for ln in hc.MAP_LUMPS}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--wad', required=True)
    ap.add_argument('--fx', required=True)
    ap.add_argument('--slotwad', default=os.path.join('build', 'heretic', 'HERETIC1_SLOTS.WAD'))
    ap.add_argument('--report')
    ap.add_argument('--asm', action='store_true')
    ap.add_argument('--patch-asm', action='store_true', help='patch heretic-fx/HD/source for the slot layout')
    a = ap.parse_args()
    if a.patch_asm:
        patch_asm(os.path.join(a.fx, 'HD', 'source'))
        return

    _, lumps = hc.read_wad(a.wad)
    maps, cur = {}, None
    for n, d in lumps:
        if hc.is_map_marker(n):
            cur = n
            maps[n] = {}
        elif cur and n in hc.MAP_LUMPS:
            maps[cur][n] = d
        else:
            cur = None
    from heretic_art import Wad, masked_textures
    masked = masked_textures(Wad(a.wad))

    thin_log = []
    slotmaps, rows = [], ['| Slot | Level | Sectors | Lines | Verts | Monsters E/M/H | Objects E/M/H | Status |',
                          '|---|---|---|---|---|---|---|---|']
    for i, (m, p, name) in enumerate(LEVELS):
        slot = SLOT_NAMES[i]
        src = level_lumps(m, p, maps)
        slotmaps.append((slot, src))
        stats = {k: hc.collections.Counter() for k in ('kept', 'dropped', 'moved', 'line_changed',
                                                       'line_unsupported', 'sector_changed', 'midtex_removed')}
        out = dict(src)
        out['THINGS'] = hc.convert_things(src['THINGS'], stats, hc.THING_MOVES.get(m) if p is None else None)
        out['THINGS'], tlog = thin_things(out['THINGS'], f'{slot} {name}')
        thin_log += tlog
        out['LINEDEFS'] = hc.convert_linedefs(src['LINEDEFS'], stats)
        out['SECTORS'] = hc.convert_sectors(src['SECTORS'], stats)
        out['SIDEDEFS'] = hc.strip_masked_midtextures(out['LINEDEFS'], src['SIDEDEFS'], masked, stats)
        lv = os.path.join(a.fx, 'HD2', 'DOOM', '1.666', 'WAD.DATA', 'LEVELS', slot)
        os.makedirs(lv, exist_ok=True)
        for ln in hc.MAP_LUMPS:
            open(os.path.join(lv, ln), 'wb').write(out[ln])
        mov = {s: 0 for s in hc.SKILLS}
        fixed = {s: 0 for s in hc.SKILLS}
        for j in range(0, len(out['THINGS']), 10):
            t, fl = struct.unpack_from('<HH', out['THINGS'], j + 6)
            if t in (1, 2, 3, 4, 11, 14) or fl & 16:
                continue
            for s, bit in hc.SKILLS.items():
                if fl & bit:
                    (mov if t in hc.MONSTER_DOOM else fixed)[s] += 1
        n = {k: len(src[l]) // sz for k, l, sz in (('sectors', 'SECTORS', 26), ('lines', 'LINEDEFS', 14),
                                                    ('vertexes', 'VERTEXES', 4))}
        probs = [f'{k} {v}>{hc.LIMITS[k]}' for k, v in n.items() if v > hc.LIMITS[k]]
        if max(mov.values()) > hc.MONSTER_BUDGET:
            probs.append(f'monsters {max(mov.values())}>{hc.MONSTER_BUDGET}')
        if max(fixed.values()) > hc.LIMITS['fixed']:
            probs.append(f'objects {max(fixed.values())}>{hc.LIMITS["fixed"]}')
        rows.append(f'| {slot} | {name} | {n["sectors"]} | {n["lines"]} | {n["vertexes"]} | '
                    f'{"/".join(map(str, mov.values()))} | {"/".join(map(str, fixed.values()))} | '
                    f'{"OK" if not probs else "**" + ", ".join(probs) + "**"} |')

    # Heretic-format slot WAD (heretic_stairs.py reads the 106/107 stair tags from it)
    allout = []
    for slot, src in slotmaps:
        allout.append((slot, b''))
        allout += [(ln, src[ln]) for ln in hc.MAP_LUMPS]
    os.makedirs(os.path.dirname(os.path.abspath(a.slotwad)), exist_ok=True)
    hc.write_wad(a.slotwad, b'PWAD', allout)
    text = '\n'.join(rows) + '\n\nThinned to the engine pools (monsters 80, objects 180 per skill):\n\n' + \
        '\n'.join('- ' + s for s in thin_log) + '\n'
    print(text)
    if a.report:
        open(a.report, 'w', encoding='utf-8').write(text)

    if a.asm:
        nxt, sec, cont, sp = tables()
        b = lambda v: ', '.join(f'{x:02d}' if x < 100 else f'${x:02x}' for x in v)
        print(';  ---- heretic_levels.py slot tables ----')
        for lbl, v in (('NextLevelI', nxt), ('SecretLevelI', sec), ('ContLevelI', cont)):
            print(lbl)
            for r in range(3):
                print(f'\tdc.b\t{b(v[r * 9:r * 9 + 9])}')
        print('NextSplatI (word, $8000 = secret level, -1 = none)')
        for r in range(3):
            print('\tdc.w\t' + ', '.join('-1' if x == 0xFF else (f'$8000+{x & 0x7f}' if x & 0x80 else str(x))
                                         for x in sp[r * 9:r * 9 + 9]))
        print('EMNames')
        for i in range(27):
            nm = LEVELS[i][2] if i < len(LEVELS) else '-'
            print(f'\tdc.b\t"{nm}",0\t\t; {SLOT_NAMES[i]}')


# ---------------------------------------------------------------------------
# Per-skill thinning to the engine's pools (movable: monsters + projectiles; fixed: everything else)
MONSTER_ORDER = [3006, 3002, 58, 3001, 9, 3005, 3004]       # removed first .. last (3003 boss never)
OBJECT_ORDER = [                                             # removed first .. last; others never
    [42], [57, 44, 43, 47, 30], [48], [2028],                # decor: wall torches, braziers/stalagmites..
    [2007], [2008], [2047], [2011], [2010], [2048], [2049],  # small ammo, vials
]
DOOM_NAME = {}
for _h, (_d, _n) in sorted(hc.THINGS.items(), reverse=True):
    if _d is not None:
        DOOM_NAME[_d] = _n
UNION_FIXED = 240
NEVER = {1, 2, 3, 4, 11, 14, 5, 6, 13, 2001, 2002, 2003, 2004, 2005, 2006, 8, 2013, 2018, 2019,
         2022, 2023, 2024, 2026, 2045, 3003}


def thin_things(raw, slot):
    import math
    th = [list(struct.unpack_from('<hhHHH', raw, i)) for i in range(0, len(raw), 10)]
    log = []

    def count(bit, pred):
        return [i for i, (x, y, a, t, f) in enumerate(th) if f & bit and not f & 16 and pred(t)]
    for sname, bit in hc.SKILLS.items():
        for kind, cap, pred, order in (
                ('monsters', hc.MONSTER_BUDGET, lambda t: t in hc.MONSTER_DOOM, [[t] for t in MONSTER_ORDER]),
                ('objects', hc.LIMITS['fixed'], lambda t: t not in hc.MONSTER_DOOM and t not in (1, 2, 3, 4, 11, 14),
                 OBJECT_ORDER)):
            cur = count(bit, pred)
            removed = collections.Counter()
            for group in order:
                while len(cur) > cap:
                    cand = [i for i in cur if th[i][3] in group]
                    if not cand:
                        break
                    # the most crowded one goes first (spreads the thinning over the map)
                    def crowd(i):
                        x, y = th[i][0], th[i][1]
                        return sum(1 for j in cur if j != i and math.hypot(th[j][0] - x, th[j][1] - y) < 640)
                    i = max(cand, key=crowd)
                    th[i][4] &= ~bit
                    removed[DOOM_NAME.get(th[i][3], th[i][3])] += 1
                    cur.remove(i)
            if removed:
                log.append(f'{slot} {sname} {kind}: -{sum(removed.values())} '
                           f'({", ".join(f"{k} x{v}" for k, v in removed.most_common())}) -> {len(cur)}')
            assert len(cur) <= cap, (slot, sname, kind, len(cur))
    # RIPDOOM also caps the level's fixed things over all skills together (E2M7 failed at 286; 249 passed)
    # multiplayer-only things (flag 16) are never used here: drop them (RIPDOOM counts them)
    for t_ in th:
        if t_[4] & 16 and t_[3] not in (1, 2, 3, 4):
            t_[4] &= ~7
    live = lambda i: th[i][4] & 7
    fixed = [i for i in range(len(th)) if live(i) and th[i][3] not in hc.MONSTER_DOOM]
    removed = collections.Counter()
    for group in OBJECT_ORDER:
        while len(fixed) > UNION_FIXED:
            cand = [i for i in fixed if th[i][3] in group]
            if not cand:
                break
            i = max(cand, key=lambda i: (sum(1 for j in fixed if j != i and
                                             math.hypot(th[j][0] - th[i][0], th[j][1] - th[i][1]) < 640)))
            th[i][4] &= ~7
            removed[DOOM_NAME.get(th[i][3], th[i][3])] += 1
            fixed.remove(i)
    if removed:
        log.append(f'{slot} all skills (RIPDOOM file limit) objects: -{sum(removed.values())} '
                   f'({", ".join(f"{k} x{v}" for k, v in removed.most_common())}) -> {len(fixed)}')
    assert len(fixed) <= UNION_FIXED, (slot, len(fixed))
    out = b''.join(struct.pack('<hhHHH', *t) for t in th if t[4] & 7 or t[3] in (1, 2, 3, 4, 11, 14))
    return out, log

# ---------------------------------------------------------------------------
# Engine patches (idempotent). Code patches are exact (old -> new) swaps; tables are regenerated.
YAH = {   # Heretic in_lude.c YAHspot[0] (320x200 screen); scaled to the SNES 256x224 like Doom's
    'E1M1': (172, 78), 'E1M2': (86, 90), 'E1M3': (73, 66), 'E1M4': (159, 95), 'E1M5': (148, 126),
    'E1M6': (132, 54), 'E1M7': (131, 74), 'E1M8': (208, 138), 'E1M9': (52, 101)}

CODE_PATCHES = {
    'rage.a': [
        # secret exit: per-slot table instead of E1M3/E2M3/E3M6 -> xM9
        ('''RAGE7700
	sta	ScoreSecret			; Player Got Episode Secret
	lda	#8				; E1M3->E1M9
	cpy	#2
	beq	RAGE7800
	lda	#17				; E2M3->E2M9
	cpy	#11
	beq	RAGE7800
	lda	#26				; E3M6->E3M9
''', '''RAGE7700
	sta	ScoreSecret			; Player Got Episode Secret
	tyx					; Heretic: per-slot secret exit
	lda	>SecretLevelI,x
'''),
        # skill 1/2 used to stop at the end of Doom's episode 1/2 (slots 9/18 are E1 parts here)
        ('	cpy	#18				; Stop at end of Episode 2 for Skill 2',
         '	cpy	#27				; Heretic: one 16-slot episode, no early stop'),
        ('	cpy	#9				; Stop at end of Episode 1 for Skill 1',
         '	cpy	#27				; Heretic: no early stop for skill 1 either'),
        # no intermission between the parts of a split map; no episode change at slot 9/18
        ('''RAGE8000
	ifn	useSCORE
	jsl	Score				; Score Screen
	endif
	mode	'A!'
	lda	Level				; Current Level
	cmp	#27				; GAME OVER?
	beq	RAGE9000			; YES!
	cmp	#9				; E2M1?
	beq	RAGE8500
	cmp	#18				; E3M1?
	beq	RAGE8500
	jmp	RAGE5000			; Next Level
''', '''RAGE8000
	ifn	useSCORE
	ldx	Level				; Heretic: 2nd/3rd part of a split map?
	lda	>ContLevelI,x
	and	#$00ff
	bne	RAGE8100			; Yes, no Score Screen
	jsl	Score				; Score Screen
RAGE8100
	endif
	mode	'A!'
	lda	Level				; Current Level
	cmp	#27				; GAME OVER?
	beq	RAGE9000			; YES!
	jmp	RAGE5000			; Next Level (one 16-slot episode)
'''),
    ],
    'score.a': [
        ('''	cpy	#10
	bcc	SCR500
	ldx	#<ScoreE2XFer			; E2M1-E2M9''', '''	cpy	#28				; Heretic: every slot is Episode 1
	bcc	SCR500
	ldx	#<ScoreE2XFer			; E2M1-E2M9'''),
        ('''	ldx	#<ScoreE1Text			; Finished Episode E1?
	cmp	#9
''', '''	ldx	#<ScoreE1Text			; Finished Episode E1?
	cmp	#27				; Heretic: E1M8 exits to 27
'''),
    ],
    'rllevels.a': [
        ('''_RIL492
	cmp	#9				; Found Correct Episode?''', '''_RIL492
	cmp	#28				; Heretic: all slots are Episode 1 (sky)'''),
    ],
    'rlmenus.a': [
        ('''	ldx	MenuSkillLevel			; Skill Level
	cpx	#2
	bcc	_RLEMCInit2''', '''	ldx	MenuSkillLevel			; Skill Level
	cpx	#99				; Heretic: Episode 1 only (all 16 slots)
	bcc	_RLEMCInit2'''),
    ],
}


def _swap_block(text, start, end_re, new):
    """Replace from the line `start` up to (not including) the first line matching end_re."""
    import re
    i = text.index(start)
    m = re.compile(end_re, re.M).search(text, i + len(start))
    return text[:i] + new + (text[m.start():] if m else '')


def patch_asm(src_dir):
    import re
    nxt, sec, cont, sp = tables()
    rd = lambda f: open(os.path.join(src_dir, f), 'rb').read().decode('latin-1')
    wr = lambda f, t: open(os.path.join(src_dir, f), 'wb').write(t.encode('latin-1'))
    for f, swaps in CODE_PATCHES.items():
        t = rd(f)
        for old, new in swaps:
            if new in t:
                continue
            assert t.count(old) == 1, (f, old[:60])
            t = t.replace(old, new)
        wr(f, t)

    def rows(lbl, v, fmt, dc):
        out = [lbl]
        for r in range(3):
            out.append(f'\t{dc}\t' + ', '.join(fmt(x) for x in v[r * 9:r * 9 + 9]))
        return '\n'.join(out) + '\n'
    num = lambda x: f'{x:02d}'
    t = rd('rage.a')
    tab = (rows('NextLevelI', nxt, num, 'dc.b') + rows('SecretLevelI', sec, num, 'dc.b') +
           rows('ContLevelI', cont, num, 'dc.b'))
    t = _swap_block(t, '\nNextLevelI\n', r'^\s*$', '\n' + tab)
    wr('rage.a', t)

    t = rd('score.a')
    spl = lambda x: '-1' if x == 0xFF else (f'$8000+{x & 0x7f}' if x & 0x80 else str(x))
    t = _swap_block(t, '\nNextSplatI\n', r'^;\n', '\n' + rows('NextSplatI', sp, spl, 'dc.w'))
    yah = []
    for i in range(27):
        m = LEVELS[i][0] if i < len(LEVELS) else 'E1M1'
        x, y = YAH[m]
        yah.append(f'\tdc.b\t({x}*$CCCC)>>16,({y}*$11eb8)>>16\t; {SLOT_NAMES[i]} = {m}')
    t = _swap_block(t, '\nScoreE1Splats', r'^\s*$', '\nScoreE1Splats\t\t\t\t; Heretic: one entry per slot (27)\n'
                    + '\n'.join(yah) + '\nScoreE2Splats\nScoreE3Splats\n')
    wr('score.a', t)

    t = rd('rllevels.a')
    names = '\n'.join(f'\tdc.b\t"{LEVELS[i][2] if i < len(LEVELS) else "-"}",0\t\t; {SLOT_NAMES[i]}' for i in range(27))
    t = _swap_block(t, '\nEMNames\n', r'^\s*$', '\nEMNames\n' + names + '\n')
    songs = '\n'.join(f'\tdc.w\t((e1m{int((LEVELS[i][0] if i < len(LEVELS) else "E1M1")[3])}_sng_MODULE<<8)|'
                      f'e1m{int((LEVELS[i][0] if i < len(LEVELS) else "E1M1")[3])}_sng)\t; {SLOT_NAMES[i]}'
                      for i in range(27))
    i = t.index('EMSONGTable\n')
    j = t.index(';\n;\t* * * * * * *       LEVEL NAMES', i)
    t = t[:i] + 'EMSONGTable\n' + songs + '\n\n' + t[j:]
    wr('rllevels.a', t)

    t = rd('rage.i')
    used = set(SLOT_NAMES[:len(LEVELS)])
    t = re.sub(r'^useE1M1ONLY(\s+)var\s+\d', r'useE1M1ONLY\1var\t0', t, flags=re.M)
    for s in SLOT_NAMES:
        t = re.sub(rf'^use{s}(\t+)var\t\d', rf'use{s}\g<1>var\t{1 if s in used else 0}', t, count=1, flags=re.M)
    wr('rage.i', t)
    print('patched rage.a, score.a, rllevels.a, rlmenus.a, rage.i')

if __name__ == '__main__':
    main()
