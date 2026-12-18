"""Heretic-style status bar mock-up at the engine's real size (216x32), built from HERETIC1.WAD art.

Background (BG2, 27x4 unique 8x8 tiles): Heretic's LIFEBAR panel (248x31) with the side margins cut to
4 px (-> exactly 216 wide, every box full width) and 5 empty rows taken out of the box middles,
plus CHAIN/CHAINBAC as the bottom 8 rows.
Sprites (OBJ, positions are a table in rlstatus.a): IN0-9 digits, ammo icon, key icons, inventory
item + SMALLIN count, LIFEGEM on the chain.

Two background colour variants:
  locked   - current palette_lock.json, each 8x8 tile picks its best of BG palettes 0-7 (no rebuild)
  replan   - one new 15-colour block for the bar (needs the ~2 h palette re-plan / MKWALL rebuild)

usage: py tools/heretic/heretic_hud_mockup.py --wad HERETIC/HERETIC1.WAD --out build/heretic/hud_mockup
       [--screen in-game-screenshot.png]
"""
import argparse
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from heretic_art import Wad, pick_block_colours          # noqa: E402
from heretic_hud import lump_rgba                         # noqa: E402

W, H = 216, 32
CUT_X = 16                                   # LIFEBAR columns 16..231 -> margins 4 px each side
KEYS_COLS = (116, 132)                       # LIFEBAR key column
DEL_ROWS = {13, 14, 15, 16, 17, 29, 30}      # empty box middles + granite below the frame
DEL_ROWS_KEYS = {2, 10, 18, 26, 27, 29, 30}  # key column: one dark row between slots instead
# boxes after the cut (x0, x1 inclusive frame columns)
BOX = {'life': (4, 44), 'ammo': (55, 89), 'keys': (100, 115), 'inv': (126, 160), 'armor': (171, 211)}
# inventory icons in the shareware WAD (no Mystic Urn / Chaos Device icons; Ovum + Wings dropped by design)
INVENTORY = ['ARTIPTN2', 'ARTIINVS', 'ARTIINVU', 'ARTITRCH', 'ARTIPWBK', 'ARTIFBMB']


def redmean(a, p):
    rm = (a[..., None, 0] + p[:, 0]) / 2
    return ((2 + rm / 256) * (a[..., None, 0] - p[:, 0]) ** 2 + 4 * (a[..., None, 1] - p[:, 1]) ** 2
            + (2 + (255 - rm) / 256) * (a[..., None, 2] - p[:, 2]) ** 2)


def quantize(rgb, cols):
    p = np.array(cols, dtype=float)
    d = redmean(rgb.astype(float), p)
    return p[d.argmin(-1)].astype(np.uint8), d.min(-1)


def build_bg(w, hpal):
    bar, _, _ = lump_rgba(w, 'LIFEBAR', hpal)
    cols = []
    for x in range(CUT_X, CUT_X + W):
        dele = DEL_ROWS_KEYS if KEYS_COLS[0] <= x < KEYS_COLS[1] else DEL_ROWS
        cols.append(bar[[y for y in range(31) if y not in dele], x])
    top = np.stack(cols, 1)                                   # 24 x 216
    assert top.shape[:2] == (24, W), top.shape
    back, _, _ = lump_rgba(w, 'CHAINBAC', hpal)
    chain, _, _ = lump_rgba(w, 'CHAIN', hpal)
    bot = back[1:9, 52:52 + W].copy()
    m = chain[:, :W, 3] > 0
    bot[m] = chain[:, :W][m]
    img = np.concatenate([top, bot], 0)
    img[img[..., 3] == 0, :3] = 0
    return img[..., :3]


def paste(canvas, a, x, y, cols=None):
    h, w_ = a.shape[:2]
    for yy in range(h):
        for xx in range(w_):
            if a[yy, xx, 3] and 0 <= y + yy < canvas.shape[0] and 0 <= x + xx < canvas.shape[1]:
                c = a[yy, xx, :3]
                if cols is not None:
                    c = quantize(c[None], cols)[0][0]
                canvas[y + yy, x + xx] = c


def number(w, hpal, canvas, n, x_right, y, cols):
    """IN digits, right-aligned like the PC bar (advance 9 px)."""
    x = x_right
    for ch in reversed(str(n)):
        a, _, _ = lump_rgba(w, 'IN' + ch, hpal)
        x -= 9 if ch != '1' else 9
        paste(canvas, a, x + (8 - a.shape[1]), y, cols)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--wad', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--lock', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'palette_lock.json'))
    ap.add_argument('--screen', help='256x224 in-game screenshot for the in-context view')
    ap.add_argument('--health', type=int, default=75)
    ap.add_argument('--ammo', type=int, default=48)
    ap.add_argument('--armor', type=int, default=100)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    w = Wad(a.wad)
    hpal = [tuple(w.by['PLAYPAL'][i * 3:i * 3 + 3]) for i in range(256)]
    lock = json.load(open(a.lock))
    slot = lock['slot_h']
    block = {b: [hpal[slot[16 * b + i]] for i in range(1, 16)] for b in range(16)}
    idx_of = {}
    for i, c in enumerate(hpal):
        idx_of.setdefault(c, i)

    bg = build_bg(w, hpal)

    # --- background variant A: locked palette, best of BG palettes 0-7 per 8x8 tile ----------
    locked = np.zeros_like(bg)
    tile_pal = np.zeros((H // 8, W // 8), dtype=int)
    for ty in range(H // 8):
        for tx in range(W // 8):
            t = bg[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8]
            best = None
            for b in range(8):
                q, err = quantize(t, block[b])
                if best is None or err.sum() < best[0]:
                    best = (err.sum(), b, q)
            locked[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8] = best[2]
            tile_pal[ty, tx] = best[1]
    # --- background variant B: one re-planned 15-colour block ------------------------------------
    import collections
    cnt = collections.Counter(idx_of[tuple(int(v) for v in c)] for c in bg.reshape(-1, 3))
    cols_b = [hpal[c] for c in pick_block_colours(cnt, hpal)][:15]
    replan, _ = quantize(bg, cols_b)

    # --- sprites --------------------------------------------------------------------------------
    num_cols = block[14]                                    # big digits + keys (OBJ palette 6)
    gem_cols = block[8]                                     # life gem (OBJ palette 0)
    inv_rgba = {n: lump_rgba(w, n, hpal)[0] for n in INVENTORY}
    icnt = collections.Counter()
    for n, ia in inv_rgba.items():
        icnt.update(idx_of[tuple(int(v) for v in c)] for c in ia[ia[..., 3] > 0][:, :3])
    inv_cols = [hpal[c] for c in pick_block_colours(icnt, hpal)][:15]

    def sprites(canvas, item='ARTIPTN2', count=3):
        lx0, lx1 = BOX['life']
        number(w, hpal, canvas, a.health, lx1 - 7, 12, num_cols)
        ax0, ax1 = BOX['ammo']
        number(w, hpal, canvas, a.ammo, ax1 - 6, 3, num_cols)
        icon, _, _ = lump_rgba(w, 'INAMGLD', hpal)
        paste(canvas, icon, (ax0 + ax1) // 2 - icon.shape[1] // 2 + 1, 13, num_cols)
        kx0, kx1 = BOX['keys']
        for k, (lump, y) in enumerate((('YKEYICON', 3), ('GKEYICON', 10), ('BKEYICON', 17))):
            ka, _, _ = lump_rgba(w, lump, hpal)
            paste(canvas, ka, kx0 + 3, y, num_cols)
        ix0, ix1 = BOX['inv']
        ia = inv_rgba[item]
        paste(canvas, ia, (ix0 + ix1) // 2 - ia.shape[1] // 2 + 1, max(1, 12 - ia.shape[0] // 2), inv_cols)
        if count > 1:
            sx = ix1 - 3
            for ch in reversed(str(count)):
                sa, _, _ = lump_rgba(w, 'SMALLIN' + ch, hpal)
                sx -= 5
                paste(canvas, sa, sx, 16, num_cols)
        ox0, ox1 = BOX['armor']
        number(w, hpal, canvas, a.armor, ox1 - 7, 12, num_cols)
        gem, _, _ = lump_rgba(w, 'LIFEGEM2', hpal)
        gx = 4 + round(a.health / 100 * (W - 8 - gem.shape[1]))
        paste(canvas, gem, gx, 24, gem_cols)
        return canvas

    bars = {'locked': sprites(locked.copy()), 'replan': sprites(replan.copy()),
            'source': sprites(bg.copy())}
    for k, v in bars.items():
        Image.fromarray(v).save(os.path.join(a.out, f'hud_{k}_1x.png'))
        Image.fromarray(v).resize((W * 4, H * 4), Image.NEAREST).save(os.path.join(a.out, f'hud_{k}_4x.png'))

    # --- annotated layout -------------------------------------------------------------------------
    S = 4
    ann = Image.fromarray(bars['locked']).resize((W * S, H * S), Image.NEAREST).convert('RGB')
    ann = Image.fromarray(np.concatenate([np.array(ann), np.zeros((70, W * S, 3), np.uint8)], 0))
    d = ImageDraw.Draw(ann)
    obj = []                                               # (x, y, w, h, label)  16x16 = 1 OAM
    lx0, lx1 = BOX['life']
    obj += [(lx1 - 7 - 27, 12, 16, 16, ''), (lx1 - 7 - 18, 12, 16, 16, ''), (lx1 - 7 - 9, 12, 16, 16, '')]
    ax0, ax1 = BOX['ammo']
    obj += [(ax1 - 6 - 27, 3, 16, 16, ''), (ax1 - 6 - 18, 3, 16, 16, ''), (ax1 - 6 - 9, 3, 16, 16, ''),
            ((ax0 + ax1) // 2 - 8, 12, 16, 16, '')]
    kx0, _ = BOX['keys']
    obj += [(kx0, y, 16, 16, '') for y in (2, 9, 16)]
    ix0, ix1 = BOX['inv']
    obj += [(ix0 + 1, 0, 16, 16, ''), (ix0 + 17, 0, 16, 16, ''), (ix0 + 1, 16, 16, 16, ''), (ix0 + 17, 16, 16, 16, '')]
    ox0, ox1 = BOX['armor']
    obj += [(ox1 - 7 - 27, 12, 16, 16, ''), (ox1 - 7 - 18, 12, 16, 16, ''), (ox1 - 7 - 9, 12, 16, 16, '')]
    gx = 4 + round(a.health / 100 * (W - 8 - 21))
    obj += [(gx, 24, 16, 16, ''), (gx + 16, 24, 16, 16, '')]
    for x, y, ow, oh, _ in obj:
        d.rectangle([x * S, y * S, (x + ow) * S - 1, (y + oh) * S - 1], outline=(0, 255, 255))
    d.text((6, H * S + 6), f'cyan = 16x16 sprites: {len(obj)} OAMs (engine reserves 32 for the HUD; '
                           f'unused ones go back to the weapon)', fill=(0, 255, 255))
    d.text((6, H * S + 24), 'background: 27x4 unique tiles, each tile one of BG palettes 0-7', fill=(255, 255, 255))
    d.text((6, H * S + 42), 'LIFE | AMMO + icon | keys | INVENTORY (count) | ARMOR   -   gem slides along the chain',
           fill=(255, 255, 255))
    ann.save(os.path.join(a.out, 'hud_layout_annotated.png'))

    # --- inventory icon sheet ------------------------------------------------------------------
    sheet = np.zeros((32, 36 * len(INVENTORY), 3), np.uint8) + 20
    for i, n in enumerate(INVENTORY):
        c = np.zeros((32, 36, 3), np.uint8) + 20
        ia = inv_rgba[n]
        paste(c, ia, 18 - ia.shape[1] // 2, 16 - ia.shape[0] // 2, inv_cols)
        sheet[:, i * 36:(i + 1) * 36] = c
    Image.fromarray(sheet).resize((sheet.shape[1] * 4, 128), Image.NEAREST).save(
        os.path.join(a.out, 'inventory_icons_4x.png'))

    # --- in context ------------------------------------------------------------------------------
    if a.screen:
        scr = np.array(Image.open(a.screen).convert('RGB'))
        for k in ('locked', 'replan'):
            s = scr.copy()
            s[168:200, 20:236] = bars[k]
            Image.fromarray(s).resize((256 * 3, 224 * 3), Image.NEAREST).save(os.path.join(a.out, f'in_game_{k}_3x.png'))
    print('tile palettes (locked):')
    print(tile_pal)
    print('re-planned bar colours:', cols_b)
    print('inventory colours:', inv_cols)
    print('sprite OAMs:', len(obj))


if __name__ == '__main__':
    main()
