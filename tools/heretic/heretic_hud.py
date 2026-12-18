"""Heretic HUD + player weapons for DOOM-FX.

Produces indexed images (Heretic palette indices, -1 = transparent) for every
HUD asset, grouped by the SNES 16-colour block that asset is drawn with:

  block  0  status bar (5 variants) + FRAG box   (Doom-FX geometry, Heretic stone/gold)
  block  8  'face' box -> life gem on a chain     (+ Doom menu skulls, re-quantised)
  block  9  staff (Fist slot) + ARMS icons
  block 10  wand (Pistol slot)          OBJ palette 2
  block 11  crossbow (Shotgun slot)     OBJ palette 3
  block 12  dragon claw (Chaingun slot) OBJ palette 4
  block 13  gauntlets (Chainsaw slot)   OBJ palette 5
  block 14  big numbers (FONTB digits) + key icons

heretic_art.py chooses the block colours, then calls write_assets().
"""
import os
import re
import struct

import numpy as np
from PIL import Image

from iff import ILBM

# weapon LBM  <-  (Heretic lump, 'gun'|'flash')     (scale per weapon, OBJ palette)
WEAPONS = {    # Doom-FX frame <- Heretic frame, following Doom's state order (ready, attack..., flash overlay)
    'Fist':     (0.66, 1, {'PUNGA0': 'STFFA0', 'PUNGB0': 'STFFB0', 'PUNGC0': 'STFFC0', 'PUNGD0': 'STFFC0'}),
    'Pistol':   (0.72, 2, {'PISGA0': 'GWNDA0', 'PISGB0': 'GWNDB0', 'PISGC0': 'GWNDD0', 'PISFA0': ('GWNDC0', 'flash')}),
    'ShotGun':  (0.60, 3, {'SHTGA0': 'CRBWA0', 'SHTGB0': 'CRBWF0', 'SHTGC0': 'CRBWG0', 'SHTGD0': 'CRBWH0',
                           'SHTFA0': ('CRBWD0', 'flash'), 'SHTFB0': ('CRBWE0', 'flash')}),
    'ChainGun': (0.64, 4, {'CHGGA0': 'BLSRA0', 'CHGGB0': 'BLSRB0',
                           'CHGFA0': ('BLSRC0', 'flash'), 'CHGFB0': ('BLSRD0', 'flash')}),
    'ChainSaw': (0.66, 5, {'SAWGC0': 'GAUNA0', 'SAWGD0': 'GAUNA0', 'SAWGA0': 'GAUNC0', 'SAWGB0': 'GAUND0'}),}
# ammo icon per weapon slot (StatArms cells, Doom-FX weapon order; staff/gauntlets use none)
AMMO_ICONS = {1: 'INAMGLD', 2: 'INAMBOW', 3: 'INAMBST'}
AMMO_ICON_H = 11
# inventory items, in heretic_hudcode's order (0 flask, 1 shadowsphere, 2 ring, 3 torch, 4 tome, 5 time bomb)
INV_ICONS = ('ARTIPTN2', 'ARTIINVS', 'ARTIINVU', 'ARTITRCH', 'ARTIPWBK', 'ARTIFBMB')
INV_DIGIT_BLOCK = 14          # count digits: OBJ palette 6, like the big numbers

# ---- Heretic status bar, 216x32 -------------------------------------------------------------
# LIFEBAR (248x31) with the side margins cut to 4 px and the empty middle rows of the boxes removed
# (24 rows), then CHAINBAC/CHAIN as the bottom 8 rows. Box columns after the cut:
# LIFE 4-44, AMMO 55-89, keys 100-115, inventory 126-160, ARMOR 171-211 (heretic_hudcode.POS).
BAR_W, BAR_H = 216, 32
BAR_CUT_X = 16
BAR_KEYS_COLS = (116, 132)                     # LIFEBAR columns of the key column
BAR_DEL_ROWS = {13, 14, 15, 16, 17, 29, 30}
BAR_DEL_ROWS_KEYS = {2, 10, 18, 26, 27, 29, 30}   # key column: keep its 3 slots, drop a row between each


def bar_rgb(hw, hpal):
    bar, _, _ = lump_rgba(hw, 'LIFEBAR', hpal)
    cols = []
    for x in range(BAR_CUT_X, BAR_CUT_X + BAR_W):
        dele = BAR_DEL_ROWS_KEYS if BAR_KEYS_COLS[0] <= x < BAR_KEYS_COLS[1] else BAR_DEL_ROWS
        cols.append(bar[[y for y in range(31) if y not in dele], x])
    top = np.stack(cols, 1)
    back, _, _ = lump_rgba(hw, 'CHAINBAC', hpal)
    chain, _, _ = lump_rgba(hw, 'CHAIN', hpal)
    bot = back[1:9, 52:52 + BAR_W].copy()
    m = chain[:, :BAR_W, 3] > 0
    bot[m] = chain[:, :BAR_W][m]
    img = np.concatenate([top, bot], 0)
    assert img.shape[:2] == (BAR_H, BAR_W) and (img[..., 3] > 0).all()
    return img[..., :3]


class Pal:
    def __init__(self, hpal):
        self.hpal = hpal
        seen, self.idx = set(), []
        for i, c in enumerate(hpal):
            if c not in seen:
                seen.add(c)
                self.idx.append(i)
        self.arr = np.array([hpal[i] for i in self.idx], dtype=float)

    def nearest(self, rgb):
        """rgb: (...,3) array -> Heretic indices."""
        a = np.asarray(rgb, dtype=float)[..., None, :]
        p = self.arr
        rm = (a[..., 0] + p[:, 0]) / 2
        d = (2 + rm / 256) * (a[..., 0] - p[:, 0]) ** 2 + 4 * (a[..., 1] - p[:, 1]) ** 2 \
            + (2 + (255 - rm) / 256) * (a[..., 2] - p[:, 2]) ** 2
        return np.array(self.idx)[d.argmin(-1)]


def lump_rgba(wad, name, hpal):
    from heretic_art import patch_pixels
    w, h, lo, to, px = patch_pixels(wad.by[name])
    a = np.zeros((h, w, 4), dtype=np.uint8)
    for (x, y), c in px.items():
        if 0 <= x < w and 0 <= y < h:
            a[y, x, :3] = hpal[c]
            a[y, x, 3] = 255
    return a, lo, to


def to_index(rgba, pal):
    out = np.full(rgba.shape[:2], -1, dtype=int)
    m = rgba[..., 3] >= 128
    if m.any():
        out[m] = pal.nearest(rgba[..., :3][m])
    return out


def scale_rgba(a, s):
    h, w = a.shape[:2]
    W, H = max(1, round(w * s)), max(1, round(h * s))
    im = Image.fromarray(a, 'RGBA')
    pre = np.array(im.resize((W, H), Image.BOX)).astype(float)
    return pre.astype(np.uint8)


def lum(rgb):
    rgb = np.asarray(rgb, dtype=float)
    return rgb[..., 0] * 0.3 + rgb[..., 1] * 0.59 + rgb[..., 2] * 0.11


def read_iff_rgb(path):
    im = ILBM.read(open(path, 'rb').read())
    idx = np.frombuffer(bytes(im.pixels), dtype=np.uint8).astype(int).reshape(im.h, im.w)
    cm = np.array([im.cmap[i] if i < len(im.cmap) else (0, 0, 0) for i in range(256)], dtype=float)
    return im, idx, cm[idx]


# ---------------------------------------------------------------------------
def build(hw, hpal, fart):
    """Return list of assets: dict(path, block, idx(HxW, -1 transparent), kind)."""
    pal = Pal(hpal)
    assets = []

    def ramp(lumps, grey=False):
        cols = set()
        for n in lumps:
            a, _, _ = lump_rgba(hw, n, hpal)
            cols |= {tuple(int(v) for v in c) for c in a[a[..., 3] > 0][:, :3]}
        if grey:
            cols = {c for c in cols if max(c) - min(c) <= 24}
        cols = sorted(cols, key=lambda c: lum(c))
        return np.array(cols, dtype=float)

    stone = ramp(['BARBACK', 'STATBAR'], grey=True)
    gold = ramp(['IN%d' % i for i in range(10)])
    gl_ = lum(gold)

    def goldify(rgba):
        """recolour a glyph onto the gold ramp by luminance."""
        out = rgba.copy()
        m = out[..., 3] > 0
        L = lum(out[..., :3][m])
        t = (L - L.min()) / max(1.0, L.max() - L.min())
        tg = gl_.min() + t * (gl_.max() - gl_.min())
        out[..., :3][m] = gold[np.abs(gl_[None, :] - tg[:, None]).argmin(1)]
        return out
    tex, _, _ = lump_rgba(hw, 'BARBACK', hpal)
    tlum = lum(tex[..., :3])
    tdev = tlum - tlum.mean()
    sl = lum(stone)
    gl = lum(gold)

    # ---- status bar: Heretic's own panel, 216x32 (heretic_hudcode.py places the sprites) ----
    im, idx, rgb = read_iff_rgb(os.path.join(fart, 'Status'))
    out = np.full(idx.shape, -2, dtype=int)
    bar = bar_rgb(hw, hpal)
    out[:BAR_H, :BAR_W] = pal.nearest(bar)
    assets.append(dict(path='Status', block=0, idx=out, orig=idx, tile_blocks=8, rgb=bar))

    # ---- frag box: keep Doom-FX geometry, repaint ---------------------------
    for name in ('StatusFrag',):
        im, idx, rgb = read_iff_rgb(os.path.join(fart, name))
        L = lum(rgb)
        H, W = idx.shape
        out = np.full((H, W), -1, dtype=int)
        yy = np.arange(H)[:, None] % 40
        label = ((yy >= 19) & (yy < 32)) if name == 'Status' else np.ones((H, 1), bool)
        text_px = (idx > 0) & (idx < 16) & (L > 140) & label
        if name == 'Status':                   # bright bevel columns are not lettering
            band = (np.arange(H) // 40) * 40 + 12
            bevel = L[np.minimum(band, H - 1)] > 140
            text_px &= ~bevel
        stone_px = (idx > 0) & (idx < 16) & ~text_px
        ys, xs = np.nonzero(stone_px)
        Ls = L[stone_px]
        k = sl.mean() / max(1.0, Ls.mean())
        target = Ls * k * 0.9 + tdev[ys % tex.shape[0], xs % tex.shape[1]] * 0.3
        pick = np.abs(sl[None, :] - target[:, None]).argmin(1)
        out[stone_px] = pal.nearest(stone[pick])
        Lt = L[text_px]
        gt = gl.min() + np.clip((Lt - 140) / 100, 0, 1) * (gl.max() - gl.min())
        out[text_px] = pal.nearest(gold[np.abs(gl[None, :] - gt[:, None]).argmin(1)])
        # pixels using other blocks (debug icon area) / index 0: keep as-is markers
        out[idx >= 16] = -2
        assets.append(dict(path=name, block=0, idx=out, orig=idx))

    # ---- numbers: Heretic IN digits, one per 16x16 cell at the patch offset (sprites 9 px apart) ----
    im, idx, _ = read_iff_rgb(os.path.join(fart, 'StatNum'))
    out = np.full(idx.shape, -1, dtype=int)
    for d in range(10):
        g, lo, to = lump_rgba(hw, 'IN%d' % d, hpal)
        gi = to_index(g, pal)
        gh, gw = gi.shape
        sub = out[-to:-to + gh, 16 * d - lo:16 * d - lo + gw]
        sub[gi >= 0] = gi[gi >= 0]
    assets.append(dict(path='StatNum', block=14, idx=out))

    # ---- keys: Heretic key gems, 10x6 -> 8x6 (middle columns dropped), both cells of each key ----
    for name, lump in (('StatKeysred', 'GKEYICON'), ('StatKeysBlue', 'BKEYICON'), ('StatKeysYellow', 'YKEYICON')):
        im, idx, _ = read_iff_rgb(os.path.join(fart, name))
        out = np.full(idx.shape, -1, dtype=int)
        g = to_index(lump_rgba(hw, lump, hpal)[0], pal)[:, [0, 1, 2, 3, 6, 7, 8, 9]]
        for cx in (0, 8):
            out[1:7, cx:cx + 8] = g
        assets.append(dict(path=name, block=14, idx=out))

    # ---- 'faces' (8x4 cells of 24x32): row 0 = life gem (every cell, OBJ palette 0); rows 1-3 of
    # cell k = inventory item k-1 (cell 0 = nothing selected). Each item is drawn in the OBJ palette
    # that suits it (heretic_hudcode sets the 9 icon OAMs' palette from _RLInvIconAttr).
    im, idx, _ = read_iff_rgb(os.path.join(fart, 'StatFaces'))
    out = np.full(idx.shape, -1, dtype=int)
    gem = to_index(lump_rgba(hw, 'LIFEGEM2', hpal)[0], pal)
    for r in range(4):
        for c in range(8):
            sub = out[r * 32:r * 32 + 8, c * 24:c * 24 + 21]
            sub[gem >= 0] = gem[gem >= 0]
    icons = []
    for k, lump in enumerate(INV_ICONS):
        a, _, _ = lump_rgba(hw, lump, hpal)
        ys, xs = np.nonzero(a[..., 3])
        a = a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        while a.shape[1] > 24:                 # 25-wide icons: drop the emptier edge column
            a = a[:, 1:] if (a[:, 0, 3] > 0).sum() <= (a[:, -1, 3] > 0).sum() else a[:, :-1]
        while a.shape[0] > 22:                 # box interior is 22 rows
            a = a[1:] if (a[0, :, 3] > 0).sum() <= (a[-1, :, 3] > 0).sum() else a[:-1]
        g = to_index(a, pal)
        gh, gw = g.shape
        cell = k + 1
        y0 = (cell // 8) * 32 + 8 + (22 - gh) // 2
        x0 = (cell % 8) * 24 + (24 - gw) // 2
        icons.append(dict(y=y0, x=x0, idx=g, lump=lump))
    smallin = [to_index(lump_rgba(hw, 'SMALLIN%d' % d, hpal)[0], pal) for d in range(10)]
    assets.append(dict(path='StatFaces', block=8, idx=out, inv_icons=icons, inv_digits=smallin))

    # menu cursor: Heretic's M_SLCTR1/2 in the two 16x16 MenuSkulls cells (block 8)
    im, idx, rgb = read_iff_rgb(os.path.join(fart, 'MenuSkulls'))
    o = np.full(idx.shape, -1, dtype=int)
    for k, lump in enumerate(('M_SLCTR1', 'M_SLCTR2')):
        a, _, _ = lump_rgba(hw, lump, hpal)
        g = to_index(scale_rgba(a, min(16 / a.shape[1], 15 / a.shape[0])), pal)
        gh, gw = g.shape
        ox, oy = k * 16 + (16 - gw) // 2, (15 - gh) // 2
        sub = o[oy:oy + gh, ox:ox + gw]
        sub[g >= 0] = g[g >= 0]
    assets.append(dict(path='MenuSkulls', block=8, idx=o))

    # menu text block: FONTB's green ramp (palette planning only; menus are drawn by heretic_menus)
    fb = [lump_rgba(hw, 'FONTB%02d' % i, hpal)[0] for i in range(1, 59) if 'FONTB%02d' % i in hw.by]
    fb = np.concatenate([a[a[..., 3] > 0][:, :3] for a in fb])
    assets.append(dict(path=None, block=2, idx=pal.nearest(fb)[None, :], palette_only=True))

    # ---- ARMS cells (32x16 per weapon slot) -> that weapon's ammo icon, top 11 rows, OBJ palette 6.
    # Only the left 24 columns are shown (3x2 OAMs; the other 2 OAMs are the inventory count digits).
    im, idx, rgb = read_iff_rgb(os.path.join(fart, 'StatArms'))
    out = np.full(idx.shape, -1, dtype=int)
    cw, vis = 32, 24
    for slot, lump in AMMO_ICONS.items():
        a, _, _ = lump_rgba(hw, lump, hpal)
        ys, xs = np.nonzero(a[..., 3])
        a = a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        s = min((vis - 2) / a.shape[1], AMMO_ICON_H / a.shape[0], 1.0)
        g = to_index(scale_rgba(a, s) if s < 1 else a, pal)
        gh, gw = g.shape
        ox, oy = slot * cw + (vis - gw) // 2, (AMMO_ICON_H - gh) // 2
        sub = out[oy:oy + gh, ox:ox + gw]
        sub[g >= 0] = g[g >= 0]
    assets.append(dict(path='StatArms', block=14, idx=out))

    # ---- player weapons ----------------------------------------------------
    for wdir, (s0, opal, frames) in WEAPONS.items():
        first = lump_rgba(hw, next(iter(frames.values())), hpal)
        bot = min(195, 32 - first[2] + first[0].shape[0] - 1)   # cut at the ready frame's bottom
        s = s0
        while True:                    # shrink until the Cutter output fits the engine's buffers
            canv = {lbm: weapon_canvas(hw, hpal, pal, src, s, bot) for lbm, src in frames.items()}
            cost = cut_budget(wdir, canv)
            if cost['ok'] or s <= 0.3:
                break
            s = round(s - 0.02, 2)
        assert cost['ok'], (wdir, cost)
        print(f'weapon {wdir}: scale {s0} -> {s}' if s != s0 else f'weapon {wdir}: scale {s}', cost['text'])
        for lbm, src in frames.items():
            kind = src[1] if isinstance(src, tuple) else 'gun'
            assets.append(dict(path=f'CUT/{wdir}/{lbm}.LBM', block=8 + opal, idx=canv[lbm],
                               weight=1.0 if kind == 'gun' else 0.6))
    return assets


LIGHTNING_TRIM = {'GAUND0': 8}   # keep only gauntlet lightning within N source px of the fists (OAM cost)


def weapon_canvas(hw, hpal, pal, src, s, bot):
    lump = src[0] if isinstance(src, tuple) else src
    a, lo, to = lump_rgba(hw, lump, hpal)
    if lump in LIGHTNING_TRIM:
        from scipy.ndimage import binary_dilation
        rgb = a[..., :3].astype(int)
        green = (a[..., 3] > 0) & (rgb[..., 1] - rgb[..., 0] >= 12) & \
            (rgb[..., 1] * 2 > rgb[..., 0] * 3) & (rgb[..., 1] * 2 > rgb[..., 2] * 3)
        near = binary_dilation((a[..., 3] > 0) & ~green, iterations=LIGHTNING_TRIM[lump])
        a = a.copy()
        a[green & ~near, 3] = 0
    x1, y1 = 1 - lo, 32 - to                       # psprite position on the 320x200 screen
    a = a[:min(a.shape[0], max(0, bot + 1 - y1))]
    g = to_index(scale_rgba(a, s), pal)
    canvas = np.full((256, 320), -1, dtype=int)
    X0 = round(134 + (x1 - 160) * s)
    Y0 = round(200 - (bot + 1 - y1) * s)
    gh, gw = g.shape
    for y in range(gh):
        Y = Y0 + y
        if not 0 <= Y < 200:
            continue
        for x in range(gw):
            X = X0 + x
            if 20 <= X < 236 and g[y, x] >= 0:
                canvas[Y, X] = g[y, x]
    return canvas


# Images shown together on one game frame (rlweapons.a WeaponFrameLists), by Cutter LBM name.
WEAPON_FRAMES = {
    'Fist': [['PUNGA0'], ['PUNGB0'], ['PUNGC0'], ['PUNGD0']],
    'Pistol': [['PISGA0'], ['PISGB0', 'PISFA0'], ['PISGC0']],
    'ShotGun': [['SHTGA0'], ['SHTGA0', 'SHTFA0'], ['SHTGA0', 'SHTFB0'], ['SHTGB0'], ['SHTGC0'], ['SHTGD0']],
    'ChainSaw': [['SAWGC0'], ['SAWGD0'], ['SAWGA0'], ['SAWGB0']],
    'ChainGun': [['CHGGA0'], ['CHGGB0', 'CHGFB0'], ['CHGGA0', 'CHGFA0']],
}
# Engine buffers (rlcut.i MaxCutMiscData / MaxCutCharDef, rle.i RLMaxCutSprOAMs = RLMaxCutSprCHRs = 98).
# The estimate below (8x8 OAMs, rows on the 8-line grid, greedy left-to-right) undercounts the real
# Cutter by up to ~15%, so the targets keep that margin.
MAX_FRAME_OAMS = 82          # per game frame (all its images), real limit 98
MAX_MISC = 600               # bytes, real limit 704
MAX_CHARS = 190              # unique 8x8 chars, real limit 7168/32 = 224


def cut_tiles(canvas):
    tiles = []
    h = canvas.shape[0]
    for y0 in range(0, h, 8):
        band = canvas[y0:y0 + 8] >= 0
        if not band.any():
            continue
        cols = np.nonzero(band.any(0))[0]
        x = -1
        for c in cols:
            if c > x:
                t = canvas[y0:y0 + 8, c:c + 8]
                t = np.pad(t, ((0, 8 - t.shape[0]), (0, 8 - t.shape[1])), constant_values=-1)
                tiles.append(t.tobytes())
                x = c + 7
    return tiles


def cut_budget(wdir, canv):
    tiles = {k: cut_tiles(v) for k, v in canv.items()}
    frame_oams = max(sum(len(tiles[i]) for i in f) for f in WEAPON_FRAMES[wdir])
    misc = sum(1 + 3 * len(t) for t in tiles.values())
    chars = len({c for t in tiles.values() for c in t})
    ok = frame_oams <= MAX_FRAME_OAMS and misc <= MAX_MISC and chars <= MAX_CHARS
    return dict(ok=ok, text=f'(est. frame OAMs {frame_oams}/{MAX_FRAME_OAMS}, misc {misc}/{MAX_MISC}, '
                            f'chars {chars}/{MAX_CHARS})')


def redmean(src, carr):
    """src (...,3), carr (n,3) -> distances (...,n)"""
    src = np.asarray(src, dtype=float)[..., None, :]
    rm = (src[..., 0] + carr[:, 0]) / 2
    return (2 + rm / 256) * (src[..., 0] - carr[:, 0]) ** 2 + 4 * (src[..., 1] - carr[:, 1]) ** 2 \
        + (2 + (255 - rm) / 256) * (src[..., 2] - carr[:, 2]) ** 2


def tile_palettes(rgb, slot_h, hpal, nblocks):
    """Each 8x8 tile of rgb takes the BG palette (CGRAM block 0..nblocks-1, as loaded from slot_h)
    that fits it best. Returns (slot indices 1..15, tile block numbers). Identical tiles are fine:
    the Status xg run uses -u00 (no character merging), so the map stays sequential.
    Near-black is snapped to black first so every box interior is the same black (only block 0 has it)."""
    H, W = rgb.shape[:2]
    rgb = rgb.copy()
    rgb[rgb.max(-1) < 24] = (2, 2, 2)
    blocks = [np.array([hpal[slot_h[16 * b + i]] for i in range(1, 16)], dtype=float) for b in range(nblocks)]
    out = np.zeros((H, W), dtype=np.uint8)
    tb = np.zeros((H // 8, W // 8), dtype=int)
    for ty in range(H // 8):
        for tx in range(W // 8):
            t = rgb[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8]
            best = min(range(nblocks), key=lambda b: redmean(t, blocks[b]).min(-1).sum())
            out[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8] = redmean(t, blocks[best]).argmin(-1) + 1
            tb[ty, tx] = best
    return out, tb


def write_tile_pal(path, tb):
    lines = [';', ';\tGenerated by tools/heretic/heretic_hud.py: status bar BG palette per 8x8 tile (<<10),',
             ';\t32 words per map row (rlinit.a _RLInitVRAMMaps)', ';', '_RLStatTilePal']
    for row in tb:
        w = [int(b) << 10 for b in row] + [0] * (32 - len(row))
        for i in range(0, 32, 8):
            lines.append('\tdc.w\t' + ','.join('$%04x' % v for v in w[i:i + 8]))
    open(path, 'wb').write(('\n'.join(lines) + '\n').encode('latin-1'))


INV_ICON_BLOCK = {'ARTIPTN2': 12}   # lump -> OBJ block (8-15) over the best fit (no OBJ purple: blue flask)


def write_inv_include(src_dir, pals, digits, block_cols, hpal):
    """rlinvattr.i: _RLInvIconAttr (OAM attribute per 'face' cell: priority 3, item's OBJ palette);
    it goes in ENGINE_RAMCODE (the status code runs while the Super FX owns the ROM bus).
    rlinvnum.i: RLInvNumDef (10 raw 4bpp 8x8 chars: Heretic SMALLIN digits at column 0-3, rows 1-6)."""
    cb = np.array([hpal[c] for c in block_cols[INV_DIGIT_BLOCK][1:]], dtype=float)
    head = [';', ';\tGenerated by tools/heretic/heretic_hud.py: inventory HUD data (heretic_hudcode.py)', ';']
    attrs = [0x30] + [0x30 | (p << 1) for p in pals]
    attrs += [0x30] * (8 - len(attrs))
    lines = head + ['_RLInvIconAttr\t\t\t\t\t; per face cell (selected item + 1), low byte = OAM attribute',
                    '\tdc.w\t' + ','.join('$%04x' % v for v in attrs)]
    open(os.path.join(src_dir, 'rlinvattr.i'), 'wb').write(('\n'.join(lines) + '\n').encode('latin-1'))
    path = os.path.join(src_dir, 'rlinvnum.i')
    lines = head + ['RLInvNumDef']
    for g in digits:
        px = np.zeros((8, 8), dtype=int)
        gh, gw = g.shape
        gm = g >= 0
        q = np.zeros(g.shape, dtype=int)
        q[gm] = redmean(np.array([hpal[c] for c in g[gm]], dtype=float), cb).argmin(-1) + 1
        x0 = 4 - gw if gw < 4 else 0        # '1' is 2 wide: right-align like the others' strokes
        px[1:1 + gh, x0:x0 + gw] = q
        b = []
        for planes in ((0, 1), (2, 3)):
            for y in range(8):
                for p in planes:
                    b.append(sum(((px[y, x] >> p) & 1) << (7 - x) for x in range(8)))
        lines.append('\tdc.b\t' + ','.join('$%02x' % v for v in b))
    open(path, 'wb').write(('\n'.join(lines) + '\n').encode('latin-1'))


def write_assets(assets, art, block_cols, hpal, fart, cutdir, slot_h=None, src_dir=None):
    """block_cols[b] = list of 16 Heretic indices (slot order within block, [0] unused)."""
    for a in assets:
        if a.get('palette_only'):
            continue
        b = a['block']
        cols = block_cols[b]
        carr = np.array([hpal[c] for c in cols[1:]], dtype=float)
        idx = a['idx']
        out = np.zeros(idx.shape, dtype=np.uint8)
        m = idx >= 0
        if a.get('tile_blocks'):
            q, tb = tile_palettes(a['rgb'], slot_h, hpal, a['tile_blocks'])
            h, w = q.shape
            out[:h, :w] = q
            m[:h, :w] = False
            write_tile_pal(os.path.join(src_dir, 'rlstatpal.i'), tb)
            print('status bar tile palettes:', ' '.join(''.join(str(v) for v in r) for r in tb))
        if m.any():
            src = np.array([hpal[c] for c in idx[m]], dtype=float)
            out[m] = redmean(src, carr).argmin(-1) + 1
        if a.get('inv_icons'):
            # each icon goes in as slot numbers of its own OBJ block; the ILBM's cmap stays block 8
            # (all 15 colours distinct, so xg keeps the slot numbers)
            assert len(set(map(tuple, carr))) == 15
            pals = []
            for ic in a['inv_icons']:
                g = ic['idx']
                gm = g >= 0
                src = np.array([hpal[c] for c in g[gm]], dtype=float)
                errs = {}
                for ob in range(8, 16):
                    cb = np.array([hpal[slot_h[16 * ob + i]] for i in range(1, 16)], dtype=float)
                    errs[ob] = redmean(src, cb).min(-1).mean()
                ob = INV_ICON_BLOCK.get(ic['lump']) or min(errs, key=errs.get)
                cb = np.array([hpal[slot_h[16 * ob + i]] for i in range(1, 16)], dtype=float)
                gh, gw = g.shape
                sub = out[ic['y']:ic['y'] + gh, ic['x']:ic['x'] + gw]
                sub[gm] = redmean(src, cb).argmin(-1) + 1
                pals.append(ob - 8)
                print('inventory icon %s: OBJ palette %d (block %d)' % (ic['lump'], ob - 8, ob))
            write_inv_include(src_dir, pals, a['inv_digits'], block_cols, hpal)
        orig = ILBM.read(open(os.path.join(fart, a['path']), 'rb').read())
        if 'orig' in a:                       # keep untouched pixels (other blocks / debug area)
            o = a['orig']
            keep = idx == -2
            out[keep] = o[keep]
        cmap = list(orig.cmap)
        for i in range(16):
            cmap[i] = tuple(hpal[cols[i]])
        # xg matches pixels to the palette by RGB, so a colour equal to slot 0 (transparent) becomes
        # transparent (the bar's black showed the 3D view through). Give slot 0 a colour of its own.
        # (Cutter LBMs left alone: changing them changes the weapons' OAM counts.)
        if not a['path'].startswith('CUT/') and cmap[0] in cmap[1:16]:
            cmap[0] = next(c for c in ((255, 0, 255), (0, 255, 255), (255, 255, 0)) if c not in cmap[:16])
        h, w = out.shape
        im = ILBM(orig.w, orig.h, bytes(out.reshape(-1)) if (w, h) == (orig.w, orig.h) else orig.pixels,
                  cmap, orig.planes, [])
        dst = os.path.join(art, a['path'])
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        open(dst, 'wb').write(im.write())
    # cut lists: set each weapon's OBJ palette
    for wdir, (s, opal, frames) in WEAPONS.items():
        p = os.path.join(cutdir, 'CutList' + wdir)
        t = open(p, 'rb').read().decode('latin-1')
        t = re.sub(r'(\n\s*)# palette\s+\d+(\s*\n)', lambda m: f'{m.group(1)}# palette {opal}{m.group(2)}', t)
        if not re.search(r'\n\s*# palette\s+\d+\s*\n', t):   # list with no per-image palette (ChainSaw):
            t = re.sub(r'(\n(\s*)\{\s*\n)(?=\s*[A-Z]{4}[A-Z]\d)',  # the default (# palette 1) would be used
                       lambda m: f'{m.group(1)}{m.group(2)}    # palette {opal}\n', t, count=1)
        assert re.search(r'\n\s*# palette\s+%d\s*\n' % opal, t), (wdir, 'no palette line')
        open(p, 'wb').write(t.encode('latin-1'))
