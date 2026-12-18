"""Heretic intermission for DOOM-FX's score screen (score.a).

Screen 1 (stats): BG1 = MAPE1 (dimmed by the engine's colour math), BG2 = Heretic labels
(FINISHED, KILLS, ITEMS, SECRETS, TIME, %, :) plus the finished level's name, OBJ = FONTB digits.
Screen 2 (map): BG1 = MAPE1, OBJ = IN_X on finished levels and IN_YAH on the next one,
BG2 = "NOW ENTERING:" and the next level's name.

Art goes through the usual xg jobs (cheap; no MKWALL rebuild):
  ART/ScoreE1   MAPE1 scaled to 256x224, 6 x 15-colour palettes, one per 8x8 tile
  ART/score     BG2 labels, palette 7 (8 colours shared with the names)
  ART/ScoreNum, ART/ScoreSplat, ART/ScoreHere   OBJ art sharing one 8-colour palette
Level names are raw 4bpp tiles + BG2 map strips (DATA/ART/SN*), streamed by score.a per level.

  py tools/heretic/heretic_intermission.py --wad HERETIC/HERETIC1.WAD --fx heretic-fx [--preview out.png]
"""
import argparse
import os
import struct
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from heretic_art import Wad                    # noqa: E402
from heretic_hud import lump_rgba              # noqa: E402
from iff import ILBM                           # noqa: E402
import heretic_levels as hl                    # noqa: E402

MAP_NAMES = {'E1M1': 'THE DOCKS', 'E1M2': 'THE DUNGEONS', 'E1M3': 'THE GATEHOUSE', 'E1M4': 'THE GUARD TOWER',
             'E1M5': 'THE CITADEL', 'E1M6': 'THE CATHEDRAL', 'E1M7': 'THE CRYPTS', 'E1M8': "HELL'S MAW",
             'E1M9': 'THE GRAVEYARD'}
MAPS = sorted(MAP_NAMES)
SX, SY = 256 / 320, 224 / 200
NAME_TILE0 = 120          # BG2 tiles: overlay 0..119, name 120..161, NOW ENTERING 162.., blank last
ENTER_TILE0 = 162
BLANK_TILE = 0            # overlay tile 0 is blank (xg: top-left of the empty overlay; checked after the art job)
PAL7 = 0x3C00             # BG2 map: priority + palette 7 (as ScoreXFer's VRAMM16 OR mask)
# screen-1 layout (SNES pixels); digit OAMs come from score.a (rows 64/84/104, time 188)
ROWS = {'KILLS': 62, 'ITEMS': 82, 'SECRETS': 102}
TIME_Y = 186


class Gfx:
    def __init__(self, wad):
        self.w = Wad(wad)
        pal = self.w.by['PLAYPAL'][:768]
        self.hpal = [tuple(pal[i * 3:i * 3 + 3]) for i in range(256)]

    def patch(self, name):
        a, lo, to = lump_rgba(self.w, name, self.hpal)
        return a.astype(np.uint8), lo, to

    def text(self, font, s, space=6):
        """RGBA strip of a string; glyphs placed by their top offsets on a common line."""
        gl = []
        for ch in s:
            if ch == ' ':
                gl.append(None)
                continue
            gl.append(self.patch(f'{font}{ord(ch) - 32:02d}'))
        top = min(-to for g in gl if g for _, _, to in [g])
        bot = max(-to + g[0].shape[0] for g in gl if g for _, _, to in [g])
        wd = sum(space if g is None else g[0].shape[1] + 1 for g in gl)
        out = np.zeros((bot - top, wd, 4), np.uint8)
        x = 0
        for g in gl:
            if g is None:
                x += space
                continue
            a, lo, to = g
            y = -to - top
            m = a[:, :, 3] > 0
            out[y:y + a.shape[0], x:x + a.shape[1]][m] = a[m]
            x += a.shape[1] + 1
        return out


def paste(dst, src, x, y):
    m = src[:, :, 3] > 0
    dst[y:y + src.shape[0], x:x + src.shape[1]][m] = src[m]


def kmeans(px, k, iters=20, seed=1):
    px = np.asarray(px, np.float64)
    uniq = np.unique(px, axis=0)
    if len(uniq) <= k:
        return uniq
    rng = np.random.default_rng(seed)
    c = uniq[rng.choice(len(uniq), k, replace=False)]
    for _ in range(iters):
        d = ((px[:, None, :] - c[None]) ** 2).sum(-1)
        lab = d.argmin(1)
        for j in range(k):
            if (lab == j).any():
                c[j] = px[lab == j].mean(0)
    return c


def nearest(px, cols):
    d = ((px[:, None, :].astype(np.int64) - np.asarray(cols, np.int64)[None]) ** 2).sum(-1)
    return d.argmin(1)


def snes(c):
    """Round to what the SNES shows (5 bits per channel)."""
    return tuple(int(round(v / 255 * 31)) * 255 // 31 for v in c)


def write_iff(path, w, h, idx, cmap):
    cm = [tuple(c) for c in cmap] + [(0, 0, 0)] * (256 - len(cmap))
    im = ILBM(w, h, bytes(idx.astype(np.uint8).reshape(-1)), cm, 8, [])
    open(path, 'wb').write(im.write())


# ---------------------------------------------------------------------------
def build_map(g):
    """MAPE1 -> 256x224 in a 320x240 canvas; 6 banks of 15 colours, one bank per 8x8 tile."""
    a, _, _ = g.patch('MAPE1')
    rgb = np.asarray(Image.fromarray(a[:, :, :3]).resize((256, 224), Image.LANCZOS), np.int64)
    tiles = rgb.reshape(28, 8, 32, 8, 3).swapaxes(1, 2).reshape(28 * 32, 64, 3)
    # cluster tiles by their mean colour + spread, then fit 15 colours per bank
    feats = np.concatenate([tiles.mean(1), tiles.std(1)], 1)
    cen = kmeans(feats, 6, iters=30)
    lab = nearest(feats, cen)
    banks = []
    for it in range(4):
        banks = []
        for b in range(6):
            px = tiles[lab == b].reshape(-1, 3) if (lab == b).any() else tiles.reshape(-1, 3)[:64]
            banks.append(kmeans(px, 15, iters=15, seed=b + 1))
        # re-assign each tile to the bank that reproduces it best
        err = np.zeros((len(tiles), 6))
        for b in range(6):
            q = np.asarray(banks[b])
            d = ((tiles[:, :, None, :] - q[None, None]) ** 2).sum(-1).min(-1)
            err[:, b] = d.sum(1)
        lab = err.argmin(1)
    cmap = [(0, 0, 0)] * 256
    idx_t = np.zeros((len(tiles), 64), np.uint8)
    for b in range(6):
        cols = [snes(c) for c in banks[b]]
        cols += [cols[-1]] * (15 - len(cols))
        for j, c in enumerate(cols):
            cmap[b * 16 + 1 + j] = c
        sel = lab == b
        if sel.any():
            idx_t[sel] = (b * 16 + 1 + nearest(tiles[sel].reshape(-1, 3), cols)).reshape(-1, 64)
    idx = idx_t.reshape(28, 32, 8, 8).swapaxes(1, 2).reshape(224, 256)
    canvas = np.zeros((240, 320), np.uint8)
    canvas[:224, :256] = idx
    preview = np.asarray(cmap, np.uint8)[idx]
    return canvas, cmap[:96], preview


def text_palette(g, strings):
    """8-colour BG2 palette (0 = transparent) fitted to every text string drawn on BG2."""
    px = []
    for font, s in strings:
        t = g.text(font, s)
        px.append(t[t[:, :, 3] > 0][:, :3])
    cols = [snes(c) for c in kmeans(np.concatenate(px), 7, iters=30)]
    cols.sort(key=lambda c: sum(c))
    return [(0, 255, 0)] + cols


def quant_rgba(a, cols):
    """RGBA -> indices into cols (index 0 = transparent)."""
    out = np.zeros(a.shape[:2], np.uint8)
    m = a[:, :, 3] > 0
    out[m] = 1 + nearest(a[m][:, :3].astype(np.int64), cols[1:])
    return out


def build_overlay(g, pal):
    ov = np.zeros((224, 320), np.uint8)
    fin = quant_rgba(g.text('FONTA', 'FINISHED'), pal)
    paste_idx(ov, fin, (256 - fin.shape[1]) // 2, 27)
    for lbl, y in ROWS.items():
        t = quant_rgba(g.text('FONTB', lbl), pal)
        paste_idx(ov, t, 40, y)
        pc = quant_rgba(g.text('FONTB', '%'), pal)
        paste_idx(ov, pc, 204, y)
    t = quant_rgba(g.text('FONTB', 'TIME'), pal)
    paste_idx(ov, t, 40, TIME_Y)
    c = quant_rgba(g.text('FONTB', ':'), pal)
    paste_idx(ov, c, 151, TIME_Y + 2)
    return ov


def paste_idx(dst, src, x, y):
    m = src > 0
    dst[y:y + src.shape[0], x:x + src.shape[1]][m] = src[m]


def tiles_4bpp(idx):
    """(H, W) indices (multiples of 8) -> list of 32-byte SNES 4bpp tiles, row-major."""
    out = []
    for ty in range(0, idx.shape[0], 8):
        for tx in range(0, idx.shape[1], 8):
            t = idx[ty:ty + 8, tx:tx + 8]
            b = bytearray(32)
            for r in range(8):
                for p in range(4):
                    v = 0
                    for c in range(8):
                        v |= ((int(t[r, c]) >> p) & 1) << (7 - c)
                    b[(p // 2) * 16 + r * 2 + (p & 1)] = v
            out.append(bytes(b))
    return out


def strip(g, pal, font, s, row_px, rows):
    """Centred text in a full-width strip of `rows` 8-px rows; returns (indices H x 256)."""
    t = quant_rgba(g.text(font, s), pal)
    out = np.zeros((rows * 8, 256), np.uint8)
    x = (256 - t.shape[1]) // 2
    paste_idx(out, t[:rows * 8 - row_px], x, row_px)
    return out


def tile_map(idx, tile0, used):
    """Tiles of a strip (blank tiles -> BLANK_TILE); returns (tile data list, map words)."""
    data, words = [], []
    blank = bytes(32)
    for t in tiles_4bpp(idx):
        if t == blank:
            words.append(PAL7 | BLANK_TILE)
            continue
        if t not in used:
            used[t] = tile0 + len(data)
            data.append(t)
        words.append(PAL7 | used[t])
    return data, words


def build_names(g, pal, outdir):
    """Per map: name tiles (NAME_TILE0..), screen-1 strip (rows 1-2), screen-2 strip (rows 1-3)."""
    os.makedirs(outdir, exist_ok=True)
    enter = strip(g, pal, 'FONTA', 'NOW ENTERING:', 5, 2)
    e_tiles, e_words = tile_map(enter, ENTER_TILE0, {})
    assert ENTER_TILE0 + len(e_tiles) <= 192, len(e_tiles)      # BG2 tiles end at OBJ char $c0 ($6C00)
    e_blob = b''.join(e_tiles)
    open(os.path.join(outdir, 'SNENTER'), 'wb').write(e_blob)
    info = {}
    for i, m in enumerate(MAPS):
        name = strip(g, pal, 'FONTB', MAP_NAMES[m], 0, 2)
        n_tiles, n_words = tile_map(name, NAME_TILE0, {})
        assert NAME_TILE0 + len(n_tiles) <= ENTER_TILE0, (m, len(n_tiles))
        blank_row = [PAL7 | BLANK_TILE] * 32
        s1 = blank_row + n_words                               # rows 0..2: blank, name x2  (rows 1-2)
        s1 = s1[32:]                                           # start at row 1
        s2 = e_words + n_words                                 # rows 1-2: NOW ENTERING, 3-4: name
        open(os.path.join(outdir, f'SNT{i}'), 'wb').write(b''.join(n_tiles))
        open(os.path.join(outdir, f'SN1M{i}'), 'wb').write(struct.pack(f'<{len(s1)}H', *s1))
        open(os.path.join(outdir, f'SN2M{i}'), 'wb').write(struct.pack(f'<{len(s2)}H', *s2))
        info[m] = (len(n_tiles), name)
    return info, enter, len(e_blob)


def obj_art(g):
    """FONTB digits + IN_X + IN_YAH on one 8-colour OBJ palette (index 0 transparent)."""
    digs = [g.patch(f'FONTB{16 + d:02d}') for d in range(10)]
    x, xl, xt = g.patch('IN_X')
    y, yl, yt = g.patch('IN_YAH')
    dpx = np.concatenate([a[a[:, :, 3] > 0][:, :3] for a, _, _ in digs])
    mpx = np.concatenate([a[a[:, :, 3] > 0][:, :3] for a in (x, y)])
    cols = [snes(c) for c in kmeans(dpx, 4, iters=30)] + [snes(c) for c in kmeans(mpx, 3, iters=30)]
    pal = [(0, 255, 0)] + cols
    num = np.zeros((224, 320), np.uint8)
    for d, (a, lo, to) in enumerate(digs):
        q = quant_rgba(a, [pal[0]] + cols[:4] + [(999, 999, 999)] * 3)
        paste_idx(num, q[:16, :16], d * 16 + (2 if a.shape[1] < 8 else 0), 0)
    splat = np.zeros((224, 320), np.uint8)
    paste_idx(splat, quant_rgba(x, [pal[0]] + [(999, 999, 999)] * 4 + cols[4:]), 12 - xl, 14 - xt)
    here = np.zeros((224, 320), np.uint8)
    paste_idx(here, quant_rgba(y, [pal[0]] + [(999, 999, 999)] * 4 + cols[4:])[:16], 0, 0)
    return pal, num, splat, here


# ---------------------------------------------------------------------------
SCORE_PATCHES = [
    # screen 1: the finished level's name after the common transfer
    ('''	ldx	#<ScoreXFer			; Transfer Common Score DataBlock
	lda	#^ScoreXFer
	jsl	XFer
''', '''	ldx	#<ScoreXFer			; Transfer Common Score DataBlock
	lda	#^ScoreXFer
	jsl	XFer
	jsr	ScoreName1			; Heretic: name of the level just finished
'''),
    # screen 2: NOW ENTERING + next name on BG2, shown with BG1+OBJ
    ('''	ldx	#<ScoreXFer2			; Transfer Score2 DataBlock
	lda	#^ScoreXFer2
	jsl	XFer
	mode	'a!'
''', '''	ldx	#<ScoreXFer2			; Transfer Score2 DataBlock
	lda	#^ScoreXFer2
	jsl	XFer
	jsr	ScoreName2			; Heretic: NOW ENTERING + next level's name
	mode	'a!'
'''),
    ('''	lda	#$1111				; BG1+OBJ
	sta	TM
''', '''	lda	#$1313				; Heretic: BG1+BG2+OBJ
	sta	TM
'''),
    # IN_YAH has one placement (no left/right arrow variants)
    ('	cmp	#256-64\n', '	cmp	#256				; Heretic: one YAH variant\n'),
    # FONTB digits are 11 px wide
    ('''	sec
	sbc	#10
	sta	Temp
''', '''	sec
	sbc	#12				; Heretic: FONTB digit spacing
	sta	Temp
'''),
    ('	ldy	#(188<<8)+141\n', '	ldy	#(188<<8)+139			; Heretic: minutes\n'),
]

ROUTINES = '''
;
;	* * * * * * *       HERETIC: LEVEL NAMES       * * * * * * *
;
	mode	'AX'
ScoreName1
	lda	Level				; Entering level -> level just finished
	and	#$00ff
	asl	a
	tax
	lda	>ScoreDoneMapI,x
	bpl	.1
	ldy	ScoreSecret			; Came through the secret level?
	beq	.0
	lda	#(8*2)				; Yes: E1M9
	bra	.1
.0
	and	#$7fff
.1
	tax
	lda	>ScoreName1T,x
	tax
	lda	#^ScoreName1T
	jsl	XFer
	mode	'AX!'
	rts
;
	mode	'AX'
ScoreName2
	lda	Level				; Entering level
	and	#$00ff
	asl	a
	tax
	lda	>ScoreEnterMapI,x
	tax
	lda	>ScoreName2T,x
	tax
	lda	#^ScoreName2T
	jsl	XFer
	mode	'AX!'
	rts

'''
ROUTINES_AT = ';\n;\t* * * * * * *       GENERATE SCORE DIGITS INTO OAMS'
DATA_MARK = '\n;\n;\t* * * * * * *       HERETIC: LEVEL NAME DATA (heretic_intermission.py)       * * * * * * *\n'


def name_tables():
    """Per slot (28 words): map index*2 of the level just finished / being entered."""
    order = []
    for m, _, _ in hl.LEVELS:
        if m not in order and m != hl.SECRET_TO:
            order.append(m)
    done, enter = [0] * 28, [0] * 28
    for i, (m, p, _) in enumerate(hl.LEVELS):
        enter[i] = MAPS.index(m) * 2
        if m == hl.SECRET_TO:
            done[i] = MAPS.index(hl.SECRET_FROM) * 2
        elif order.index(m) > 0:
            prev = order[order.index(m) - 1]
            done[i] = MAPS.index(prev) * 2
            if prev == hl.SECRET_FROM:                  # E1M7: from E1M6, or from E1M9 after the secret
                done[i] |= 0x8000
                assert MAPS.index(hl.SECRET_TO) == 8
    return done, enter


def patch_score(src_dir, ntiles, elen):
    path = os.path.join(src_dir, 'score.a')
    t = open(path, 'rb').read().decode('latin-1')
    for old, new in SCORE_PATCHES:
        if new in t:
            continue
        assert t.count(old) == 1, old[:50]
        t = t.replace(old, new)
    if 'ScoreName1\n' not in t:
        i = t.index(ROUTINES_AT)
        t = t[:i] + ROUTINES.lstrip('\n') + t[i:]
    if DATA_MARK in t:
        t = t[:t.index(DATA_MARK)]
    done, enter = name_tables()
    w = lambda v: ', '.join(f'${x:04x}' for x in v)
    d = [DATA_MARK, ';', '\tSECTION\tSCORENAMES,RELOC,BASE=$80000000,RORG=$400000', '']
    d += ['ScoreDoneMapI\t\t\t\t; per slot: map*2 finished ($8000: E1M9 if ScoreSecret)']
    d += [f'\tdc.w\t{w(done[r:r + 7])}' for r in range(0, 28, 7)]
    d += ['ScoreEnterMapI\t\t\t\t; per slot: map*2 entered']
    d += [f'\tdc.w\t{w(enter[r:r + 7])}' for r in range(0, 28, 7)]
    d += ['ScoreName1T', '\tdc.w\t' + ', '.join(f'<SN1L{i}' for i in range(9))]
    d += ['ScoreName2T', '\tdc.w\t' + ', '.join(f'<SN2L{i}' for i in range(9))]
    d += ['SNZero', '\tdc.w\t0']

    def xf(kind, src, dest, ln):
        return [f'\tdc.w\t{kind}', f'\tdc.4\t{src}', f'\tdc.4\t{dest}', f'\tdc.w\t{ln}', '\tdcb.w\t2,0']
    for i in range(9):
        nb = ntiles[MAPS[i]] * 32
        d += [f'SN1L{i}'] + xf('xftVRAM16+xftRAW', f'SNT{i}', f'$6000+({NAME_TILE0}*16)', nb) + \
             xf('xftVRAM16+xftRAW', f'SN1M{i}', '$7800+(1*32)', 2 * 32 * 2) + ['\tdc.w\txftEnd']
        d += [f'SN2L{i}'] + xf('xftVRAMF16+xftRAW', 'SNZero', '$7800', 28 * 32 * 2) + \
             xf('xftVRAM16+xftRAW', f'SNT{i}', f'$6000+({NAME_TILE0}*16)', nb) + \
             xf('xftVRAM16+xftRAW', 'SNENTER', f'$6000+({ENTER_TILE0}*16)', elen) + \
             xf('xftVRAM16+xftRAW', f'SN2M{i}', '$7800+(1*32)', 4 * 32 * 2) + ['\tdc.w\txftEnd']
    for i in range(9):
        d += [f'SNT{i}', f'\timage\tRLDATA:ART/SNT{i}', f'SN1M{i}', f'\timage\tRLDATA:ART/SN1M{i}',
              f'SN2M{i}', f'\timage\tRLDATA:ART/SN2M{i}']
    d += ['SNENTER', '\timage\tRLDATA:ART/SNENTER', '']
    t = t.rstrip('\n') + '\n' + '\n'.join(d) + '\n'
    open(path, 'wb').write(t.encode('latin-1'))
    print('patched', path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--wad', required=True)
    ap.add_argument('--fx', required=True)
    ap.add_argument('--preview')
    ap.add_argument('--patch-asm', action='store_true')
    a = ap.parse_args()
    g = Gfx(a.wad)
    art = os.path.join(a.fx, 'HD2', 'REALITY2', 'ART')
    data = os.path.join(a.fx, 'HD2', 'REALITY2', 'DATA', 'ART')
    bk = os.path.join('build', 'heretic', 'art_backup_score')
    os.makedirs(bk, exist_ok=True)
    for n in ('ScoreE1', 'score', 'ScoreNum', 'ScoreSplat', 'ScoreHere'):
        if not os.path.exists(os.path.join(bk, n)):
            open(os.path.join(bk, n), 'wb').write(open(os.path.join(art, n), 'rb').read())

    canvas, mcmap, mprev = build_map(g)
    write_iff(os.path.join(art, 'ScoreE1'), 320, 240, canvas, mcmap)

    strings = [('FONTA', 'FINISHED'), ('FONTA', 'NOW ENTERING:')] + [('FONTB', s) for s in MAP_NAMES.values()] + \
              [('FONTB', 'KILLS ITEMS SECRETS TIME %:')]
    tpal = text_palette(g, strings)
    ov = build_overlay(g, tpal)
    write_iff(os.path.join(art, 'score'), 320, 224, ov, tpal)
    info, enter, elen = build_names(g, tpal, data)

    opal, num, splat, here = obj_art(g)
    write_iff(os.path.join(art, 'ScoreNum'), 320, 224, num, opal)
    write_iff(os.path.join(art, 'ScoreSplat'), 320, 224, splat, opal)
    write_iff(os.path.join(art, 'ScoreHere'), 320, 224, here, opal)
    print('name tiles per map:', {m: n for m, (n, _) in info.items()}, 'enter blob', elen)
    if a.patch_asm:
        patch_score(os.path.join(a.fx, 'HD', 'source'), {m: n for m, (n, _) in info.items()}, elen)

    if a.preview:
        tp = np.asarray(tpal, np.uint8)
        op = np.asarray(opal, np.uint8)
        nxt, sec, cont, sp = hl.tables()
        # screen 1: after E1M4 (entering E1M5 pt.1); screen 2: same
        s1 = (mprev.astype(np.float64) * 0.55).astype(np.uint8)
        nm = info['E1M4'][1]
        for img, oy in ((nm, 8),):
            m = img > 0
            s1[oy:oy + img.shape[0]][m] = tp[img[m]]
        m = ov[:224, :256] > 0
        s1[m] = tp[ov[:224, :256][m]]

        def dig(scr, val, x, y, n=None):
            s = str(val) if n is None else str(val).zfill(n)
            for k, ch in enumerate(reversed(s)):
                d = int(ch)
                cell = num[0:16, d * 16:d * 16 + 16]
                mm = cell > 0
                xx = x - 12 * k
                scr[y:y + 16, xx:xx + 16][mm] = op[cell[mm]]
        dig(s1, 87, 189, 64)
        dig(s1, 100, 189, 84)
        dig(s1, 33, 189, 104)
        dig(s1, 4, 139, 188)
        dig(s1, 7, 167, 188, 2)
        s2 = mprev.copy()
        e = np.concatenate([enter, info['E1M5'][1]])
        m = e > 0
        s2[8:8 + e.shape[0]][m] = tp[e[m]]  # rows 1..4
        for mp in ('E1M1', 'E1M2', 'E1M3', 'E1M4'):
            x, y = hl.YAH[mp]
            x, y = int(x * SX), int(y * SY)
            cell = splat[0:24, 0:24]
            mm = cell > 0
            s2[y - 14:y + 10, x - 12:x + 12][mm] = op[cell[mm]]
        x, y = hl.YAH['E1M5']
        x, y = int(x * SX), int(y * SY)
        cell = here[0:16, 0:48]
        mm = cell > 0
        s2[y - 14:y + 2, x:x + 48][mm] = op[cell[mm]]
        both = np.concatenate([s1, np.zeros((224, 8, 3), np.uint8), s2], 1)
        Image.fromarray(both).resize((both.shape[1] * 2, 448), Image.NEAREST).save(a.preview)
        print('preview', a.preview)


if __name__ == '__main__':
    main()
