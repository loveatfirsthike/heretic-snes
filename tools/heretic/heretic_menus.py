"""Heretic title screen, menus and fonts for DOOM-FX (called by heretic_art.py).

  Title        Heretic TITLE 320x200 -> 256x224 (aspect-correct on SNES), Mode 1 BG1 4bpp:
               8 sub-palettes x 15 colours, chosen per tile; own CMAP (xg keeps Title.rgb).
               Palette 3 entries 7/11 (= TextFont pixels 55/59) are reserved for the text font.
  MainMenu,    same line positions as Doom-FX (cursor y = line top + 54, set in rlmenus.a), Heretic
  SkillMenu,   wording, FONTB (green, CGRAM block 2) where it fits, else FONTA re-lit green.
  EpisodeMenu  The Music/Sounds On/Off toggle swaps the 16x16 cell right of "O" with the
               "FF" (state 0, x 0-15) / "N" (state 1, x 16-31) cells at tile rows 9-10.
  TextFont     8x8 ASCII grid (char c at 8*(c%16), 8*(c//16)), pixel 59 = face, 55 = shadow.
  rlfont       same grid, direct 8bpp slots (drawn into the 3D view): FONTA in locked slots.
"""
import os

import numpy as np
from PIL import Image

from iff import ILBM
from heretic_hud import lump_rgba, lum, read_iff_rgb

MENUS = {   # IFF: [(top y, left x, text, font)]; font None = FONTB if the menu fits, else FONTA
    'MainMenu': [(2, 61, 'RESTART LEVEL'), (20, 61, 'NEW GAME'), (40, 61, 'MUSIC: O', 'toggle', 128),
                 (56, 61, 'SOUNDS: O', 'toggle', 144), (74, 61, 'CHEATS')],
    'CheatMenu': [(0, 74, 'CHEATS', 'B'), (24, 40, 'GOD MODE: O', 'toggle'), (42, 40, 'FULL HEALTH'),
                  (60, 40, 'ALL WEAPONS'), (78, 40, 'LEVEL SELECT')],
    'SkillMenu': [(0, 41, 'CHOOSE SKILL LEVEL:', 'B'), (18, 42, 'THOU NEEDETH A WET-NURSE'),
                  (33, 42, 'YELLOWBELLIES-R-US'), (48, 42, 'BRINGEST THEM ONETH'),
                  (63, 42, 'THOU ART A SMITE-MEISTER'), (78, 42, 'BLACK PLAGUE POSSESSES THEE')],
    'EpisodeMenu': [(4, 57, 'WHICH EPISODE?', 'B'), (26, 34, 'CITY OF THE DAMNED'),
                    (43, 34, "HELL'S MAW"), (60, 34, "THE DOME OF D'SPARIL")],
}
SCREEN_W = 256
MENU_ROWS = {'MainMenu': 14, 'CheatMenu': 14}   # 8px rows (xg -s32,<rows>); others keep their IFF height
TOGGLE_Y = 96              # hidden On/Off cells (tile rows 12-13; rlmenus.a _RLMenuToggle2 reads them)
TEMPLATE = 'MainMenu'      # fork IFF used as the template for menus the fork doesn't have


class Font:
    def __init__(self, hw, hpal, name, space, gap=1):
        self.gap = gap
        self.g = {}
        for i in range(1, 60):
            n = f'{name}{i:02d}'
            if n in hw.by:
                self.g[chr(32 + i)] = lump_rgba(hw, n, hpal)[0]
        self.space = space
        self.h = max(a.shape[0] for a in self.g.values())

    def width(self, text):
        return sum(self.g[c].shape[1] + self.gap if c in self.g else self.space for c in text.upper()) - self.gap

    def draw(self, canvas, x, y, text):
        """canvas: HxWx4 float RGBA; glyphs top-aligned (Heretic MN_DrText)."""
        for c in text.upper():
            if c not in self.g:
                x += self.space
                continue
            a = self.g[c]
            h, w = a.shape[:2]
            sub = canvas[y:y + h, x:x + w]
            m = a[:sub.shape[0], :sub.shape[1], 3] > 0
            sub[m] = a[:sub.shape[0], :sub.shape[1]][m]
            x += w + self.gap
        return x


def relight(rgba, ramp):
    """recolour by luminance onto ramp (Nx3, dark->light)."""
    out = rgba.astype(float).copy()
    m = out[..., 3] > 0
    if not m.any():
        return out
    L = lum(out[..., :3][m])
    t = (L - L.min()) / max(1.0, L.max() - L.min())
    rl = lum(ramp)
    tg = rl.min() + t * (rl.max() - rl.min())
    out[..., :3][m] = ramp[np.abs(rl[None, :] - tg[:, None]).argmin(1)]
    return out


def nearest(rgb, cols):
    """rgb (N,3), cols (K,3) -> index into cols (redmean)."""
    a = np.asarray(rgb, float)[:, None, :]
    p = np.asarray(cols, float)[None, :, :]
    rm = (a[..., 0] + p[..., 0]) / 2
    d = (2 + rm / 256) * (a[..., 0] - p[..., 0]) ** 2 + 4 * (a[..., 1] - p[..., 1]) ** 2 \
        + (2 + (255 - rm) / 256) * (a[..., 2] - p[..., 2]) ** 2
    return d.argmin(-1)


def write_iff(path, orig, pixels, cmap):
    im = ILBM(pixels.shape[1], pixels.shape[0], bytes(pixels.astype(np.uint8).reshape(-1)), cmap, orig.planes, [])
    open(path, 'wb').write(im.write())


# ---------------------------------------------------------------------------
def menus(hw, hpal, fart, art, block2):
    """block2: 16 Heretic indices of CGRAM block 2 ([0] unused). Returns toggle columns."""
    fb = Font(hw, hpal, 'FONTB', 8)
    fa = Font(hw, hpal, 'FONTA', 4, gap=0)
    cols2 = np.array([hpal[c] for c in block2[1:]], float)
    greens = np.array(sorted({tuple(hpal[c]) for c in block2[1:]}, key=lambda c: lum(c)), float)
    greens = greens[(greens[:, 1] > greens[:, 0])]              # the FONTB ramp only
    patch = {'toggle': {}, 'shift': {}}
    for name, lines in MENUS.items():
        src = os.path.join(fart, name)
        im, idx, _ = read_iff_rgb(src if os.path.exists(src) else os.path.join(fart, TEMPLATE))
        H, W = idx.shape
        if name in MENU_ROWS:
            H = MENU_ROWS[name] * 8
        canvas = np.zeros((H, W, 4), float)
        items = [l for l in lines if len(l) < 4 or l[3] != 'B']
        fits = all(l[1] + fb.width(l[2]) <= SCREEN_W - 4 for l in items)
        ifont = fb if fits else fa
        over = max(l[1] + ifont.width(l[2]) - (SCREEN_W - 4) for l in items)
        dx = -max(0, over)                       # shift the menu (and its cursor) left to fit
        patch['shift'][name] = dx
        for l in lines:
            y, x, text = l[:3]
            kind = l[3] if len(l) > 3 else None
            font = fb if kind == 'B' else ifont
            x += dx if kind != 'B' else min(0, dx)
            if font is fa:
                tmp = np.zeros_like(canvas)
                font.draw(tmp, x, y, text)
                tmp = relight(tmp, greens)
                m = tmp[..., 3] > 0
                canvas[m] = tmp[m]
            else:
                font.draw(canvas, x, y, text)
            if kind == 'toggle':
                end = x + font.width(text)
                col = -(-(end + 1) // 8)        # first tile column after the "O"
                patch['toggle'][text] = col
        # toggle cells: state 0 "FF" at x 0-15, state 1 "N" at x 16-31, rows TOGGLE_Y..+15 (hidden);
        # the glyph sits where it would inside the 16x16 cell at (toggle x, line top rounded to tile)
        for l in lines:
            if len(l) > 3 and l[3] == 'toggle':
                cell_y = (l[0] // 8) * 8          # toggle row = line top // 8 in rlmenus.a
                for k, word in enumerate(('FF', 'N')):
                    tmp = np.zeros((16, 16, 4), float)
                    fb.draw(tmp, 0, l[0] - cell_y, word)
                    canvas[TOGGLE_Y:TOGGLE_Y + 16, k * 16:k * 16 + 16] = tmp
                break
        out = np.zeros((H, W), int)
        m = canvas[..., 3] > 0
        out[m] = 32 + 1 + nearest(canvas[..., :3][m], cols2)
        cmap = list(im.cmap)
        for i in range(16):
            cmap[32 + i] = tuple(hpal[block2[i]])
        write_iff(os.path.join(art, name), im, out, cmap)
    return patch


def text_fonts(hw, hpal, fart, art, rl, names=('TextFont', 'rlfont')):
    """TextFont (pixels 59 face / 55 shadow) and rlfont (direct slots) from FONTA."""
    fa = Font(hw, hpal, 'FONTA', 5)

    def cell_glyph(ch):
        """FONTA glyph at native size in an 8x8 cell: FONTA draws a 1-px dark outline around a face of
        at most 7x5 (that outline is what makes glyphs 9 wide). Keep the face pixels unscaled and add a
        1-px drop shadow right/below, so every glyph fits the engine's 8x8 cells without resampling.
        -> RGBA 8x8 (shadow pixels: alpha 255, RGB (0,0,0) marker via alpha channel value 128)."""
        a = fa.g.get(ch.upper())
        if a is None:
            return None
        a = a.astype(float)
        face = (a[..., 3] > 0) & (lum(a[..., :3]) >= 30)
        if not face.any():
            return None
        ys, xs = np.nonzero(face)
        x0, x1 = xs.min(), xs.max()
        w = x1 - x0 + 1
        if w > 7:                                   # never expected; keep the left 7 columns
            x1 = x0 + 6
            w = 7
        cell = np.zeros((8, 8, 4), float)
        ox = (7 - w) // 2
        for y, x in zip(ys, xs):
            if x > x1 or y > 6:
                continue
            cy, cx = y, ox + (x - x0)                # FONTA rows 1..5 hold the face -> cell rows 1..5
            for dy, dx in ((1, 1), (0, 1), (1, 0)):   # drop shadow, under any face pixel
                if cy + dy < 8 and cx + dx < 8 and cell[cy + dy, cx + dx, 3] == 0:
                    cell[cy + dy, cx + dx] = (0, 0, 0, 128)
        for y, x in zip(ys, xs):
            if x > x1 or y > 6:
                continue
            cell[y, ox + (x - x0)] = list(a[y, x, :3]) + [255]
        return cell

    def line_glyph(ch):
        """rlfont (automap name, pickup messages): FONTA glyph with its outline, unscaled, at its patch
        offset in the font's 10-row line box; rows 1-8 kept (as in heretic_credits.py), so tall letters
        keep their foot and all letters share a baseline."""
        n = f'FONTA{ord(ch) - 32:02d}'
        if ch.islower() or n not in hw.by:
            return None
        a, _, top = lump_rgba(hw, n, hpal)
        box = np.zeros((10, 9, 4), float)
        h, w = min(a.shape[0], 10 + top), min(a.shape[1], 9)
        box[-top:-top + h, :w] = a[:h, :w]
        box[..., 3] = np.where(box[..., 3] > 0, 255, 0)
        return box[1:9, :8]

    def mask_glyph(mask):
        """Engine (Doom) glyph shape drawn in FONTA silver with the same drop shadow."""
        cell = np.zeros((8, 8, 4), float)
        for y, x in zip(*np.nonzero(mask)):
            for dy, dx in ((1, 1), (0, 1), (1, 0)):
                if y + dy < 8 and x + dx < 8 and not mask[y + dy, x + dx]:
                    cell[y + dy, x + dx] = (0, 0, 0, 128)
        cell[mask] = (200, 200, 200, 255)
        return cell

    # xg (-ms) stores each distinct 8x8 tile once, but rltext.a / TextFont index the font by character
    # code. Two identical cells would collapse into one and shift every later character (a duplicate
    # ',' '<' '>' printed 'WAND' as 'ZDQG'), so every character cell must be unique.
    for name in names:
        im, idx, _ = read_iff_rgb(os.path.join(fart, name))
        out = idx.copy()
        seen = set()

        def paint(g):
            cell = np.zeros((8, 8), int)
            face = g[..., 3] == 255
            shade = g[..., 3] == 128
            if name == 'TextFont':                     # 2 colours only: bright face 59, rest 55
                cell[face & (lum(g[..., :3]) >= 60)] = 59
                cell[(face & (lum(g[..., :3]) < 60)) | shade] = 55
            else:
                slots = np.array(rl[1:], float)
                cell[face] = 1 + nearest(g[..., :3][face], slots)
                cell[shade] = 1 + nearest(np.array([[24.0, 24.0, 24.0]]), slots)[0]
            return cell

        for code in range(33, 128):
            cx, cy = 8 * (code % 16), 8 * (code // 16)
            orig = idx[cy:cy + 8, cx:cx + 8]
            if not (orig > 0).any():
                continue                                    # keep the engine's charset coverage
            g = line_glyph(chr(code)) if name == 'rlfont' else cell_glyph(chr(code))
            cands = []
            if g is not None:
                cands.append(paint(g))
                if chr(code).islower():                 # lower case = upper-case FONTA glyph, 1 px lower
                    cands.append(np.roll(cands[0], 1, 0) if not cands[0][7].any() else np.roll(cands[0], 1, 1))
            cands.append(paint(mask_glyph(orig > 0)))   # engine's own shape in Heretic colours
            cands.append(orig)
            cell = next((c for c in cands if c.tobytes() not in seen), None)
            assert cell is not None, (name, chr(code))
            seen.add(cell.tobytes())
            out[cy:cy + 8, cx:cx + 8] = cell
        write_iff(os.path.join(art, name), im, out, im.cmap)


def title(hw, hpal, fart, art, font_cols):
    """font_cols: {55: rgb, 59: rgb} reserved in the title palette for TextFont."""
    from heretic_art import patch_pixels
    w, h, _, _, px = patch_pixels(hw.by['TITLE'])
    src = np.zeros((h, w, 3), np.uint8)
    for (x, y), c in px.items():
        if 0 <= x < w and 0 <= y < h:
            src[y, x] = hpal[c]
    img = np.array(Image.fromarray(src, 'RGB').resize((256, 224), Image.LANCZOS)).astype(float)
    T = img.reshape(28, 8, 32, 8, 3).transpose(0, 2, 1, 3, 4).reshape(896, 64, 3)
    rng = np.random.default_rng(1)
    fixed = {3: {7: font_cols[55], 11: font_cols[59]}}

    def kmeans(pts, k, iters=12, init=None):
        cen = pts[rng.choice(len(pts), k, replace=len(pts) < k)] if init is None else init
        for _ in range(iters):
            lab = nearest(pts, cen)
            for j in range(k):
                if (lab == j).any():
                    cen[j] = pts[lab == j].mean(0)
        return cen

    # 1. group tiles by mean colour, 2. 15 colours per group, 3. reassign tiles by error; repeat
    lab = nearest(T.mean(1), kmeans(T.mean(1), 8))
    pals = []
    for it in range(4):
        pals = []
        for p in range(8):
            pts = T[lab == p].reshape(-1, 3) if (lab == p).any() else T.reshape(-1, 3)
            pts = pts[rng.choice(len(pts), min(len(pts), 6000), replace=False)]
            free = [i for i in range(1, 16) if i not in fixed.get(p, {})]
            cen = kmeans(pts, len(free))
            pal = np.zeros((16, 3))
            pal[free] = cen
            for i, c in fixed.get(p, {}).items():
                pal[i] = c
            pals.append(pal)
        err = np.zeros((896, 8))
        for p in range(8):
            q = pals[p][1:]
            d = nearest(T.reshape(-1, 3), q)
            err[:, p] = (np.abs(T.reshape(-1, 3) - q[d]).sum(1)).reshape(896, 64).sum(1)
        lab = err.argmin(1)
    out = np.zeros((224, 320), int)
    for t in range(896):
        ty, tx = divmod(t, 32)
        p = lab[t]
        d = nearest(T[t], pals[p][1:]) + 1
        out[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8] = (p * 16 + d).reshape(8, 8)
    im = ILBM.read(open(os.path.join(fart, 'Title'), 'rb').read())
    cmap = [(0, 0, 0)] * 256
    for p in range(8):
        for i in range(1, 16):
            cmap[p * 16 + i] = tuple(int(round(v)) for v in pals[p][i])
    write_iff(os.path.join(art, 'Title'), im, out, cmap)
    prev = np.array([cmap[v] for v in out.reshape(-1)], np.uint8).reshape(224, 320, 3)[:, :256]
    return prev


def raven_logo(src, fart, art):
    """Replace the publisher logo page (Logo2 = Williams; US build) with the Raven Software logo.
    Logo2 is BG1 mode 1, one 16-colour palette: 320x224 ILBM, 4 planes, art in the visible 256x224."""
    if not os.path.exists(src):
        return None
    img = Image.open(src).convert('RGB')
    w, h = img.size
    s = min(1.0, 240.0 / w, 208.0 / h)
    if s < 1.0:
        img = img.resize((int(w * s), int(h * s)), Image.LANCZOS)
        w, h = img.size
    canvas = np.zeros((224, 256, 3), np.uint8)
    x0, y0 = (256 - w) // 2, (224 - h) // 2
    canvas[y0:y0 + h, x0:x0 + w] = np.array(img)
    q = Image.fromarray(canvas).quantize(colors=16, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pl = (q.getpalette()[:48] + [0] * 48)[:48]
    pal = np.array(pl, int).reshape(16, 3)
    idx = np.array(q)
    # index 0 must be the black backdrop: swap the darkest palette entry into slot 0
    dark = int(np.argmin(pal.sum(1)))
    pal[[0, dark]] = pal[[dark, 0]]
    idx = np.where(idx == 0, dark, np.where(idx == dark, 0, idx))
    pal[0] = (0, 0, 0)
    out = np.zeros((224, 320), int)
    out[:, :256] = idx
    im = ILBM.read(open(os.path.join(fart, 'Logo2'), 'rb').read())
    cmap = [tuple(int(v) for v in c) for c in pal]
    write_iff(os.path.join(art, 'Logo2'), im, out, cmap)
    return np.array([cmap[v] for v in out.reshape(-1)], np.uint8).reshape(224, 320, 3)[:, :256]


def patch_rlmenus(text, patch):
    """Move the Music/Sounds toggle cells and the cursor x of shifted menus (rlmenus.a data tables)."""
    import re
    t = text
    for word, row, old in (('MUSIC: O', 5, 16), ('SOUNDS: O', 7, 18)):
        col = patch['toggle'][word]
        t = t.replace(f'(({row}*32)+{old})', f'(({row}*32)+{col})')
    blocks = {'MainMenu': '_RLMainMenuData', 'SkillMenu': '_RLSkillMenuData', 'EpisodeMenu': '_RLEpisodeMenuData'}
    for name, label in blocks.items():
        dx = patch['shift'].get(name, 0)
        if not dx:
            continue
        i = t.index(label + '\n') if label + '\n' in t else t.index(label + '\r\n')
        j = t.index('MenuKeys Terminator', i)
        seg = re.sub(r'\((\d+)<<8\)\+(\d+)', lambda m: f'({m.group(1)}<<8)+{int(m.group(2)) + dx}', t[i:j])
        t = t[:i] + seg + t[j:]
    return t


# ---------------------------------------------------------------------------
LEVEL_MENU = {'rows': 14, 'title': None, 'y0': 8, 'pitch': 12, 'x0': 16, 'right': 210, 'gap': -1}


def level_menu(hw, hpal, fart, art, block2, names):
    """LevelMenu IFF: FONTA title + `names` (FONTA, relit green) in two columns of 8, 14 tile rows.
    Returns (preview rgb, #tiles, [(x, y) art position of each name]).
    The cursor arrow is an OBJ, masked outside the 3D view (art x 0-215): it needs ~16 px left of each column."""
    fa = Font(hw, hpal, 'FONTA', 4, gap=LEVEL_MENU['gap'])     # outlines overlap 1 px: fits two columns
    cols2 = np.array([hpal[c] for c in block2[1:]], float)
    greens = np.array(sorted({tuple(hpal[c]) for c in block2[1:]}, key=lambda c: lum(c)), float)
    greens = greens[(greens[:, 1] > greens[:, 0])]
    im, idx, _ = read_iff_rgb(os.path.join(fart, TEMPLATE))
    L = LEVEL_MENU
    H, W = L['rows'] * 8, idx.shape[1]
    half = (len(names) + 1) // 2
    x2 = L['right'] - max(fa.width(n) for n in names[half:])
    assert x2 >= L['x0'] + max(fa.width(n) for n in names[:half]) + 16, 'level names too wide'
    pos = [((L['x0'], x2)[i // half], L['y0'] + (i % half) * L['pitch']) for i in range(len(names))]
    tmp = np.zeros((H, W, 4), float)
    if L['title']:
        ty, title = L['title']
        fa.draw(tmp, (216 - fa.width(title)) // 2, ty, title)
    for (x, y), n in zip(pos, names):
        fa.draw(tmp, x, y, n)
    canvas = relight(tmp, greens)
    out = np.zeros((H, W), int)
    m = canvas[..., 3] > 0
    out[m] = 32 + 1 + nearest(canvas[..., :3][m], cols2)
    cmap = list(im.cmap)
    for i in range(16):
        cmap[32 + i] = tuple(hpal[block2[i]])
    write_iff(os.path.join(art, 'LevelMenu'), im, out, cmap)
    tiles = {out[r:r + 8, c:c + 8].tobytes() for r in range(0, H, 8) for c in range(0, W, 8)}
    rgb = np.array([cmap[v] for v in out.reshape(-1)], np.uint8).reshape(H, W, 3)
    return rgb, len(tiles), pos