"""Heretic art -> DOOM-FX (Reality Engine) data.

Builds, from HERETIC1.WAD, everything the engine's art tools consume:

  palette  RLDATA:COLOUR/BASERGB.RGB + COLOURMAPS (written directly; same maths
           as RIPDOOM -p/-c with -u -a), RLART:BaseRGBReMap (new CMAP).
           Heretic's 254 distinct colours are assigned one-to-one to the 255
           SNES slots so the 3D view shows every Heretic colour exactly; the
           assignment (scipy linear_sum_assignment) keeps slots that the still-
           Doom HUD / weapon / menu art uses as close as possible to their old
           colour.
  walls    DOOMIFF:WALLS/<TEX> IFFs (one composed image per texture), WallList,
           TextureList(+2) for MKWALL / MKTEX / RIPDOOM.
  flats    FLOORLIST (solid colour per flat: average colour -> nearest slot).
  images   RLART:IMAGES/<slot> IFFs for MKWALL -i (monsters, items, props,
           projectiles) per IMAGE_MAP, ImageList (with the 3 barrel-explosion
           entries the shipped list lacks).  Doom images that stay are
           re-quantised to the new palette.

Doom originals are always read from the pristine community fork, so the script
is idempotent.  Usage:
  py -I tools/heretic/heretic_art.py HERETIC/HERETIC1.WAD --fx heretic-fx
        --fork DOOM-FX-master/DOOM-FX-master_community_fork --report art.md
"""
import argparse
import collections
import json
import os
import struct
import sys

import numpy as np
from scipy.optimize import linear_sum_assignment

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from iff import ILBM  # noqa: E402

MAPS = ['E1M%d' % i for i in range(1, 10)]

# ---------------------------------------------------------------------------
# Doom-FX image slot  <-  Heretic sprite lump  [, lift in pixels]
# Slot order/count is fixed by rlimages.i; see notes/ENGINE_NOTES.md.
IMAGE_MAP = {
    # player (deathmatch / corpse)
    **{f'PLAY{f}{r}': f'PLAY{f}{r}' for f in 'ABCDEFG' for r in ('1', f'3{f}7', '5')},
    'PLAYH0': 'PLAYH0', 'PLAYI0': 'PLAYJ0', 'PLAYJ0': 'PLAYL0', 'PLAYK0': 'PLAYN0', 'PLAYN0': 'PLAYP0',
    # Soldier slot <- Disciple of D'Sparil
    'POSSA1': 'WZRDA1', 'POSSB1': 'WZRDB1', 'POSSC1': 'WZRDA1', 'POSSD1': 'WZRDB1',
    'POSSE1': 'WZRDC1', 'POSSF1': 'WZRDD1', 'POSSG1': 'WZRDE1',
    'POSSH0': 'WZRDF0', 'POSSI0': 'WZRDG0', 'POSSJ0': 'WZRDI0', 'POSSK0': 'WZRDK0', 'POSSL0': 'WZRDM0',
    'POSSU0': 'WZRDM0',
    # Sergeant slot <- Undead Warrior
    'SPOSA1': 'KNIGA1', 'SPOSB1': 'KNIGB1', 'SPOSC1': 'KNIGC1', 'SPOSD1': 'KNIGD1',
    'SPOSE1': 'KNIGE1', 'SPOSF1': 'KNIGF1', 'SPOSG1': 'KNIGH1',
    'SPOSH0': 'KNIGI0', 'SPOSI0': 'KNIGJ0', 'SPOSJ0': 'KNIGK0', 'SPOSK0': 'KNIGM0', 'SPOSL0': 'KNIGO0',
    # Imp (Trooper) slot <- Nitrogolem
    'TROOA1': 'MUMMA1', 'TROOB1': 'MUMMB1', 'TROOC1': 'MUMMC1', 'TROOD1': 'MUMMD1',
    'TROOE1': 'MUMMX1', 'TROOF1': 'MUMMY1', 'TROOG1': 'MUMMY1', 'TROOH1': 'MUMMH1',
    'TROOI0': 'MUMMI0', 'TROOJ0': 'MUMMK0', 'TROOK0': 'MUMMM0', 'TROOL0': 'MUMMO0', 'TROOM0': 'MUMMP0',
    'TROOU0': 'MUMMP0',
    # Demon slot (and Spectre) <- Golem
    'SARGA1': 'MUMMA1', 'SARGB1': 'MUMMB1', 'SARGC1': 'MUMMC1', 'SARGD1': 'MUMMD1',
    'SARGE1': 'MUMME1', 'SARGF1': 'MUMMF1', 'SARGG1': 'MUMMG1', 'SARGH1': 'MUMMH1',
    'SARGI0': 'MUMMI0', 'SARGK0': 'MUMMK0', 'SARGL0': 'MUMMM0', 'SARGN0': 'MUMMP0',
    # Cacodemon slot <- Fire Gargoyle (burning death frames)
    'HEADA1': 'IMPXA1', 'HEADB1': 'IMPXD1', 'HEADC1': 'IMPXE1', 'HEADD1': 'IMPXE1',
    'HEADE1': 'IMPXF1', 'HEADF1': 'IMPXG1',
    'HEADH0': 'IMPXS0', 'HEADJ0': 'IMPXU0', 'HEADK0': 'IMPXW0', 'HEADL0': 'IMPXZ0',
    # Lost Soul slot <- Gargoyle
    'SKULA1': 'IMPXA1', 'SKULB1': 'IMPXB1', 'SKULC1': 'IMPXD1', 'SKULD1': 'IMPXE1',
    'SKULE1': 'IMPXG1', 'SKULF0': 'IMPXH0', 'SKULH0': 'IMPXJ0', 'SKULI0': 'IMPXL0',
    # Baron slot <- Iron Lich (one float frame, one attack frame)
    'BOSSA1': 'HEADA1', 'BOSSB1': 'HEADA1', 'BOSSC1': 'HEADA1', 'BOSSD1': 'HEADA1',
    'BOSSE1': 'HEADA1', 'BOSSF1': 'HEADB1', 'BOSSG1': 'HEADB1', 'BOSSH1': 'HEADA1',
    'BOSSI0': 'HEADC0', 'BOSSJ0': 'HEADD0', 'BOSSK0': 'HEADE0', 'BOSSL0': 'HEADG0', 'BOSSM0': 'HEADI0',
    # weapon pickups (Phoenix Rod / Hellstaff / Firemace are not in the shareware WAD)
    'SHOTA0': 'WBOWA0', 'CSAWA0': 'WGNTA0', 'MGUNA0': 'WBLSA0',
    # keys: green key -> red slot
    'RKEYA0': 'AKYYA0', 'BKEYA0': 'BKYYA0', 'YKEYA0': 'CKYYA0',
    'RSKUA0': 'AKYYA0', 'BSKUA0': 'BKYYA0', 'YSKUA0': 'CKYYA0',
    # ammo
    'BPAKA0': 'BAGHA0', 'CLIPA0': 'AMG1A0', 'AMMOA0': 'AMG2A0', 'SHELA0': 'AMC1A0', 'SBOXA0': 'AMC2A0',
    # health / armour / artifacts
    'STIMA0': 'PTN1A0', 'MEDIA0': 'PTN2A0',
    'BON1B0': 'EGGCA0', 'BON1C0': 'EGGCB0', 'BON1D0': 'EGGCC0',
    'BON2A0': 'SOARA0', 'BON2B0': 'SOARB0', 'BON2D0': 'SOARC0',
    'ARM1A0': 'SHLDA0',
    'PINVA0': 'INVUA0', 'PINVC0': 'INVUB0', 'PINVD0': 'INVUC0',
    'PSTRA0': 'PWBKA0', 'PINSA0': 'INVSA0', 'PINSC0': 'INVSA0', 'PINSD0': 'INVSA0',
    'PMAPA0': 'SPMPA0', 'PMAPB0': 'SPMPA0', 'PMAPC0': 'SPMPA0',
    'PVISA0': 'TRCHA0', 'PVISB0': 'TRCHB0',
    # props
    'BAR1A0': 'PPODA0', 'BAR1B0': 'PPODB0',
    'BEXPC0': 'PPODC0', 'BEXPD0': 'PPODD0', 'BEXPE0': 'PPODF0',
    'COLUA0': 'BARLA0', 'ELECA0': 'KGZ1A0', 'TRE1A0': 'STGLA0', 'COL2A0': 'SMPLA0', 'SMITA0': 'STGSA0',
    'TREDA0': 'SRTCA0', 'TREDB0': 'SRTCB0', 'TREDC0': 'SRTCC0', 'TREDD0': 'SRTCB0',
    'SMBTA0': 'KFR1A0', 'SMBTB0': 'KFR1C0', 'SMBTC0': 'KFR1E0', 'SMBTD0': 'KFR1G0',
    # Flaming Skull Rock slot (Doom 42, animated) <- wall torch, lifted off the floor
    'FSKUA0': ('WTRHA0', 'lift'), 'FSKUB0': ('WTRHB0', 'lift'), 'FSKUC0': ('WTRHC0', 'lift'),
    # projectiles
    'BAL1A0': 'FX15A1', 'BAL1B0': 'FX15B1', 'BAL1C0': 'FX15D0', 'BAL1D0': 'FX15E0', 'BAL1E0': 'FX15G0',
    'BAL2A0': 'FX10A0', 'BAL2B0': 'FX10B0', 'BAL2C0': 'FX10D0', 'BAL2D0': 'FX10E0', 'BAL2E0': 'FX10G0',
    'BAL7A1A5': 'FX05A0', 'BAL7B1B5': 'FX05B0', 'BAL7C0': 'FX05D0', 'BAL7D0': 'FX05E0', 'BAL7E0': 'FX05G0',
}
BARREL_EXP = ['BEXPC0', 'BEXPD0', 'BEXPE0']     # missing from the shipped ImageList

# In-game art still from Doom: its palette slots get priority in the assignment.
HUD_ART = ['TextFont', 'DebugFont', 'RLFONT', 'MainMenu', 'SkillMenu', 'EpisodeMenu', 'SPRITES/PAUSE']


# ---------------------------------------------------------------------------
class Wad:
    def __init__(self, path):
        d = open(path, 'rb').read()
        _, n, off = struct.unpack_from('<4sII', d, 0)
        self.lumps = []
        for i in range(n):
            pos, size, name = struct.unpack_from('<II8s', d, off + 16 * i)
            self.lumps.append((name.rstrip(b'\0').decode('ascii', 'replace').upper(), d[pos:pos + size]))
        self.by = {}
        for nm, dat in self.lumps:
            self.by.setdefault(nm, dat)

    def between(self, start, end):
        out, inside = collections.OrderedDict(), False
        for nm, dat in self.lumps:
            if nm in start:
                inside = True
            elif nm in end:
                inside = False
            elif inside and dat:
                out.setdefault(nm, dat)
        return out

    def maps(self):
        res, cur = {}, None
        for nm, dat in self.lumps:
            if len(nm) == 4 and nm[0] == 'E' and nm[2] == 'M':
                cur = nm
                res[cur] = {}
            elif cur and nm in ('THINGS', 'LINEDEFS', 'SIDEDEFS', 'VERTEXES', 'SEGS',
                                'SSECTORS', 'NODES', 'SECTORS', 'REJECT', 'BLOCKMAP'):
                res[cur][nm] = dat
            else:
                cur = None
        return res


def patch_pixels(data):
    """Doom patch -> (w, h, leftoff, topoff, {(x,y): index})."""
    w, h, lo, to = struct.unpack_from('<hhhh', data, 0)
    px = {}
    for x in range(w):
        p = struct.unpack_from('<I', data, 8 + 4 * x)[0]
        top = -1
        while p < len(data) and data[p] != 0xFF:
            row, length = data[p], data[p + 1]
            top = row if row > top else top + row          # tall-patch convention
            for k in range(length):
                px[(x, top + k)] = data[p + 3 + k]
            p += length + 4
    return w, h, lo, to, px


def textures(wad):
    pn = wad.by['PNAMES']
    pnames = [pn[4 + 8 * i:12 + 8 * i].rstrip(b'\0').decode('ascii', 'replace').upper()
              for i in range(struct.unpack_from('<I', pn, 0)[0])]
    out = collections.OrderedDict()
    for tl in ('TEXTURE1', 'TEXTURE2'):
        d = wad.by.get(tl)
        if not d or len(d) < 8:
            continue
        for i in range(struct.unpack_from('<I', d, 0)[0]):
            o = struct.unpack_from('<I', d, 4 + 4 * i)[0]
            name = d[o:o + 8].rstrip(b'\0').decode('ascii', 'replace').upper()
            w, h = struct.unpack_from('<hh', d, o + 12)
            n = struct.unpack_from('<H', d, o + 20)[0]
            patches = []
            for k in range(n):
                x, y, pi = struct.unpack_from('<hhH', d, o + 22 + 10 * k)
                patches.append((x, y, pnames[pi]))
            out.setdefault(name, (w, h, patches))
    return out


def compose(wad, tex, cache={}):
    w, h, patches = tex
    img = [[-1] * w for _ in range(h)]
    for x0, y0, pname in patches:
        if pname not in cache:
            cache[pname] = patch_pixels(wad.by[pname]) if pname in wad.by else (0, 0, 0, 0, {})
        for (x, y), c in cache[pname][4].items():
            X, Y = x0 + x, y0 + y
            if 0 <= X < w and 0 <= Y < h:
                img[Y][X] = c
    return img


def masked_textures(wad):
    """Textures with see-through pixels (webs, chains, grates)."""
    return {n for n, t in textures(wad).items() if any(c < 0 for row in compose(wad, t) for c in row)}


def used_textures(wad, maps=MAPS):
    used = set()
    allmaps = wad.maps()
    for m in maps:
        sd = allmaps[m]['SIDEDEFS']
        for i in range(0, len(sd), 30):
            for o in (4, 12, 20):
                n = sd[i + o:i + o + 8].rstrip(b'\0').decode('ascii', 'replace').upper()
                if n != '-':
                    used.add(n)
    return used


def switch_partner(name):
    for a, b in (('OFF', 'ON'), ('ON', 'OFF')):
        if name.startswith('SW') and name.endswith(a):
            return name[:-len(a)] + b
    return None


# ---------------------------------------------------------------------------
def rgb_dist(a, b):
    """'redmean' perceptual RGB distance."""
    rm = (a[0] + b[0]) / 2
    dr, dg, db = a[0] - b[0], a[1] - b[1], a[2] - b[2]
    return ((2 + rm / 256) * dr * dr + 4 * dg * dg + (2 + (255 - rm) / 256) * db * db) ** 0.5


def snes_colour(r, g, b):
    """RIPDOOM ConvertPlayPal colour with -a (gamma) and -u (round)."""
    mx = max(r, g, b)
    d5 = mx or 1
    d1 = min(256 - mx, d5 * 4)
    d1 = ((d1 << 8) // d5) & 0xFFFF
    d1 = (((d1 * 12) >> 8) & 0xFFFF) + 0x100
    out = []
    for c in (r, g, b):
        v = (c * d1) >> 8
        v = 255 if v >= 256 else min(v + 4, 255)
        out.append(v >> 3)
    return out[0] | out[1] << 5 | out[2] << 10


def hud_slots(art, doom_rl):
    """RL palette slots referenced by in-game Doom art (status bar, faces, fonts, weapons...)."""
    files = [os.path.join(art, f) for f in HUD_ART]
    slots = collections.Counter()
    for p in files:
        im = ILBM.read(open(p, 'rb').read())
        used = [c for c in set(im.pixels) if c and c < len(im.cmap)]
        if all(im.cmap[c] == doom_rl[c] for c in used):             # direct slots
            slots.update(used)
            continue
        best = max(range(16), key=lambda b: sum(im.cmap[c] == doom_rl[b * 16 + (c & 15)] for c in used))
        slots.update(best * 16 + (c & 15) for c in used)
    return slots


def pick_block_colours(counter, hpal, n=15):
    """Weighted k-medoids: n Heretic indices representing `counter` {index: weight}."""
    items = [(c, w) for c, w in counter.items() if w > 0]
    uniq = {}
    for c, w in items:
        uniq[hpal[c]] = (uniq.get(hpal[c], (c, 0))[0], uniq.get(hpal[c], (c, 0))[1] + w)
    cand = [v for v in uniq.values()]
    if len(cand) <= n:
        return [c for c, _ in cand]
    cols = np.array([hpal[c] for c, _ in cand], dtype=float)
    wts = np.array([w for _, w in cand], dtype=float)
    D = np.array([[rgb_dist(a, b) for b in cols] for a in cols])
    med = [int(wts.argmax())]
    while len(med) < n:                    # farthest-first seeding, weighted
        dmin = D[:, med].min(1)
        med.append(int((dmin * np.sqrt(wts)).argmax()))
    for _ in range(20):
        assign = D[:, med].argmin(1)
        new = []
        for k in range(n):
            members = np.nonzero(assign == k)[0]
            if len(members) == 0:
                new.append(med[k])
                continue
            cost = (D[np.ix_(members, members)] * wts[members][:, None]).sum(0)
            new.append(int(members[cost.argmin()]))
        if new == med:
            break
        med = new
    return [cand[m][0] for m in med]


def build_palette(hwad, doom_rl, hud, hud_blocks, world):
    """hud: Counter of Doom-HUD slots still in use (menus/fonts/PAUSE).
    hud_blocks: {block: Counter(Heretic index -> weight)} for Heretic HUD art.
    world: Counter(Heretic index -> pixel count) for walls/sprites."""
    hpal = [tuple(hwad.by['PLAYPAL'][i * 3:i * 3 + 3]) for i in range(256)]
    seen, hidx = {}, []
    for i, c in enumerate(hpal):
        if c not in seen:
            seen[c] = i
            hidx.append(i)
    slot_h = [0] * 256
    fixed = set()
    block_cols = {}
    for b, cnt in sorted(hud_blocks.items()):
        cnt = {seen[hpal[c]]: w for c, w in cnt.items()}
        cols = sorted(pick_block_colours(collections.Counter(cnt), hpal), key=lambda c: sum(hpal[c]))
        cols = cols[:15]                   # a short block leaves its tail slots to the world colours
        block_cols[b] = [0] + cols + [cols[-1]] * (15 - len(cols))
        for k, c in enumerate(cols):
            slot_h[b * 16 + 1 + k] = c
            fixed.add(b * 16 + 1 + k)
    present = {slot_h[s] for s in fixed}
    free = [s for s in range(1, 256) if s not in fixed]
    missing = [h for h in hidx if h not in present]
    dropped = []
    if len(missing) > len(free):           # merge the least-missed colours
        def score(h):
            others = [hpal[o] for o in hidx if o != h]
            return (world.get(h, 0) + 1) * min(rgb_dist(hpal[h], o) for o in others)
        missing.sort(key=score)
        dropped = missing[:len(missing) - len(free)]
        missing = missing[len(missing) - len(free):]
    w = np.array([1.0 if hud.get(s) else 0.25 for s in free])
    cost = np.array([[rgb_dist(doom_rl[s], hpal[h]) for h in missing] for s in free]) * w[:, None]
    rows, cols = linear_sum_assignment(cost)
    used = set()
    for r, c in zip(rows, cols):
        slot_h[free[r]] = missing[c]
        used.add(free[r])
    for s in free:                         # spare slots: nearest Heretic colour
        if s not in used:
            slot_h[s] = min(hidx, key=lambda h: rgb_dist(doom_rl[s], hpal[h]))
    slot_h[0] = 0
    remap, rl, err = finish_palette(hpal, slot_h, doom_rl)
    return hpal, slot_h, remap, rl, err, block_cols, dropped


# Floors whose average colour hides what they are: teleporter pads (average = the walls' brown) and lava
# (average = dark grey). Colours from the palette, RGB.
FLAT_COLOURS = {'FLTTELE': (80, 164, 252), 'FLTLAVA': (150, 40, 4)}


def write_floorlist(bin_dir, hw, hpal, rl, remap):
    """One solid colour (palette slot) per flat -> FLOORLIST, read by RIPDOOM."""
    fl = []
    for name, d in hw.between(('F_START', 'FF_START'), ('F_END', 'FF_END')).items():
        if len(d) < 4096 or name == 'F_SKY1':         # flowing water and lava are 4160 bytes (they scroll)
            continue
        d = d[:4096]
        c = FLAT_COLOURS.get(name[:7]) or tuple(sum(hpal[i][k] for i in d) / 4096 for k in range(3))
        fl += [name, 'DOOMIFF:FLOORS/' + name, str(nearest_slot(c, rl)), '']
    fl += ['F_SKY1', 'DOOMIFF:FLOORS/F_SKY1', str(remap[0]), '']
    for fn in ('FLOORLIST', 'FLOORLIST2'):
        open(os.path.join(bin_dir, fn), 'w', newline='\n').write('\n'.join(fl) + '\n')
    return fl


def finish_palette(hpal, slot_h, doom_rl):
    """slot -> Heretic index table  =>  Heretic index -> slot remap, slot colours, shift vs Doom."""
    seen = {}
    for i, c in enumerate(hpal):
        seen.setdefault(c, i)
    remap = [0] * 256
    owner = {}
    for s in range(255, 0, -1):            # prefer the lowest slot holding a colour
        owner[slot_h[s]] = s
    for i, c in enumerate(hpal):
        h = seen[c]
        if h not in owner:                 # dropped: nearest colour that is present
            h = min(owner, key=lambda o: rgb_dist(hpal[o], c))
        remap[i] = owner[h]
    rl = [hpal[slot_h[s]] for s in range(256)]
    err = {s: rgb_dist(doom_rl[s], rl[s]) for s in range(1, 256)}
    return remap, rl, err


def write_colour(path_rgb, path_cmaps, hwad, slot_h, remap):
    pp = hwad.by['PLAYPAL']
    npal = len(pp) // 768
    out = bytearray()
    for p in range(14):
        base = (p if p < npal else 0) * 768
        for s in range(256):
            h = slot_h[s]
            out += struct.pack('<H', snes_colour(*pp[base + h * 3:base + h * 3 + 3]))
    open(path_rgb, 'wb').write(out)
    cm = hwad.by['COLORMAP']
    nmaps = len(cm) // 256
    res = bytearray()
    for k in range(34):
        row = bytearray(256)
        src = cm[(k if k < nmaps else nmaps - 1) * 256:][:256]
        for s in range(1, 256):
            row[s] = remap[src[slot_h[s]]]
        row[0] = 0
        res += row
    open(path_cmaps, 'wb').write(res)


def nearest_slot(c, rl):
    return min(range(1, 256), key=lambda s: rgb_dist(c, rl[s]))


def ilbm(w, h, pixels, rl):
    W = (w + 15) // 16 * 16
    buf = bytearray(W * h)
    for y in range(h):
        buf[y * W:y * W + w] = bytes(pixels[y * w:(y + 1) * w])
    return ILBM(W, h, bytes(buf), rl).write()


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('wad')
    ap.add_argument('--fx', required=True, help='working DOOM-FX tree (heretic-fx)')
    ap.add_argument('--fork', required=True, help='pristine community fork (Doom originals)')
    ap.add_argument('--report')
    ap.add_argument('--palette-lock', default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                         'palette_lock.json'),
                    help='slot layout to reuse (written on first run / --repalette)')
    ap.add_argument('--repalette', action='store_true', help='re-plan the palette and overwrite the lock')
    a = ap.parse_args()

    fx, fork = a.fx, a.fork
    ART, DATA = os.path.join(fx, 'HD2/REALITY2/ART'), os.path.join(fx, 'HD2/REALITY2/DATA')
    DIFF, DDATA = os.path.join(fx, 'HD2/DOOM/1.666/IFF'), os.path.join(fx, 'HD2/DOOM/1.666/WAD.DATA')
    SRC, BIN = os.path.join(fx, 'HD/source'), os.path.join(fx, 'HD3/REALITY/binaries')
    FART, FSRC = os.path.join(fork, 'HD2/REALITY2/ART'), os.path.join(fork, 'HD/source')
    for d in (os.path.join(DIFF, 'WALLS'), os.path.join(DDATA, 'PALETTES'), os.path.join(DATA, 'COLOUR')):
        os.makedirs(d, exist_ok=True)

    hw = Wad(a.wad)
    rep = ['# Heretic art -> DOOM-FX', '']

    # ---- palette ---------------------------------------------------------
    remap_iff = ILBM.read(open(os.path.join(FART, 'BaseRGBReMap'), 'rb').read())
    doom_rl = remap_iff.cmap
    hud = hud_slots(FART, doom_rl)
    import heretic_hud
    hpal0 = [tuple(hw.by['PLAYPAL'][i * 3:i * 3 + 3]) for i in range(256)]
    hud_assets = heretic_hud.build(hw, hpal0, FART)
    hud_blocks = collections.defaultdict(collections.Counter)
    for asset in hud_assets:
        v = asset['idx'][asset['idx'] >= 0]
        for c, n in zip(*np.unique(v, return_counts=True)):
            hud_blocks[asset['block']][int(c)] += n * asset.get('weight', 1.0)
    world = collections.Counter()
    texs0 = textures(hw)
    for t in used_textures(hw):
        if t in texs0:
            world.update(c for row in compose(hw, texs0[t]) for c in row if c >= 0)
    spr0 = hw.between(('S_START', 'SS_START'), ('S_END', 'SS_END'))
    for m in IMAGE_MAP.values():
        lump = m[0] if isinstance(m, tuple) else m
        world.update(patch_pixels(spr0[lump])[4].values())
    lock = a.palette_lock
    if os.path.exists(lock) and not a.repalette:
        # frozen palette: HUD/weapon art is re-quantised to the locked blocks, so walls and
        # sprites keep their slot numbers and need no MKWALL rebuild
        L = json.load(open(lock))
        hpal, slot_h = hpal0, L['slot_h']
        block_cols = {int(b): c for b, c in L['block_cols'].items()}
        dropped = L['dropped']
        remap, rl, err = finish_palette(hpal, slot_h, doom_rl)
        print(f'palette: frozen by {lock} (--repalette to re-plan; then MKWALL walls+images must rerun)')
    else:
        hpal, slot_h, remap, rl, err, block_cols, dropped = build_palette(hw, doom_rl, hud, hud_blocks, world)
        json.dump({'slot_h': [int(x) for x in slot_h],
                   'block_cols': {str(b): [int(x) for x in c] for b, c in block_cols.items()},
                   'dropped': [int(x) for x in dropped]}, open(lock, 'w'))
        print(f'palette: re-planned, wrote {lock}. Walls and images must be re-imaged (MKWALL).')
    heretic_hud.write_assets(hud_assets, ART, block_cols, hpal, FART, os.path.join(fx, 'HD3/REALITY/CUT'),
                             slot_h=slot_h, src_dir=SRC)
    # title screen, menus, fonts (menus draw in CGRAM block 2 = FONTB green)
    import heretic_menus
    mpatch = heretic_menus.menus(hw, hpal, FART, ART, [slot_h[32 + i] for i in range(16)])
    heretic_menus.text_fonts(hw, hpal, FART, ART, rl)
    heretic_menus.title(hw, hpal, FART, ART, {55: (70, 70, 70), 59: (222, 222, 222)})
    heretic_menus.raven_logo(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..',
                                          'raven_logo_replace_williams.jpg'), FART, ART)
    menu_src = open(os.path.join(FSRC, 'rlmenus.a'), 'rb').read().decode('latin-1')
    open(os.path.join(SRC, 'rlmenus.a'), 'wb').write(
        heretic_menus.patch_rlmenus(menu_src, mpatch).encode('latin-1'))
    write_colour(os.path.join(DATA, 'COLOUR/BASERGB.RGB'), os.path.join(DATA, 'COLOUR/COLOURMAPS'),
                 hw, slot_h, remap)
    remap_iff.cmap = rl
    open(os.path.join(ART, 'BaseRGBReMap'), 'wb').write(remap_iff.write())
    open(os.path.join(DDATA, 'PALETTES/PLAYPAL'), 'wb').write(hw.by['PLAYPAL'])
    open(os.path.join(DDATA, 'PALETTES/COLORMAP'), 'wb').write(hw.by['COLORMAP'])
    he = sorted(err[s] for s in hud)
    rep += ['## Palette', '',
            f'{len(set(slot_h[1:]))} distinct Heretic colours in 255 SNES slots; HUD blocks '
            f'{sorted(block_cols)} hold Heretic HUD/weapon colours. Merged into neighbours: '
            f'{len(dropped)} rare colours {dropped}. '
            f'{len(hud)} slots still used by Doom menu/font art: colour shift median '
            f'{he[len(he) // 2]:.0f}, max {he[-1]:.0f} (redmean RGB units).', '']

    doom_to_new = {s: nearest_slot(doom_rl[s], rl) for s in range(1, 256)}
    doom_to_new[0] = 0

    # ---- walls -----------------------------------------------------------
    texs = textures(hw)
    used = used_textures(hw)
    masked = masked_textures(hw)
    walls = set(t for t in used if t in texs and t not in masked)
    walls |= {switch_partner(t) for t in walls if switch_partner(t) in texs}
    bad = [t for t in walls if texs[t][0] & (texs[t][0] - 1) or texs[t][0] > 256 or texs[t][1] > 255]
    walls -= set(bad)
    walls = sorted(walls)
    avg = {}
    for t in walls:
        img = compose(hw, texs[t])
        w, h, _ = texs[t]
        px = [remap[c] if c >= 0 else remap[0] for row in img for c in row]
        open(os.path.join(DIFF, 'WALLS', t), 'wb').write(ilbm(w, h, px, rl))
        cs = [hpal[c] for row in img for c in row if c >= 0]
        avg[t] = tuple(sum(c[i] for c in cs) / len(cs) for i in range(3))
    # sky: 128x128 (Heretic SKY1 is wider; keep every n-th column)
    sw, sh, _ = texs['SKY1']
    sky = compose(hw, texs['SKY1'])
    step = max(1, sw // 128)
    spx = [remap[max(sky[y][x * step], 0)] for y in range(min(128, sh)) for x in range(128)]
    # MKWALL packs wall strips by overlapping a column's tail with the next column's head. The
    # renderer addresses the sky as column*128 (rldrawf.a), so any overlap shifts every later column
    # and shows as seams. Strips are stored bottom-up, so the top-row pixel is each strip's last
    # byte: make it a slot used nowhere else in the sky and no overlap is possible.
    used_sky = set(spx[128:])
    top = [rl[v] for v in spx[:128]]
    mean_top = tuple(sum(c[i] for c in top) / 128 for i in range(3))
    seal = min((s for s in range(1, 256) if s not in used_sky),
               key=lambda s: sum((rl[s][i] - mean_top[i]) ** 2 for i in range(3)))
    spx[:128] = [seal] * 128
    cols = [tuple(spx[y * 128 + x] for y in range(128)) for x in range(128)]
    assert all(cols[x] != cols[(x + 1) % 128] for x in range(128)), 'identical adjacent sky columns'
    for sk in ('_SKY1', '_SKY2'):
        open(os.path.join(DIFF, 'WALLS', sk), 'wb').write(ilbm(128, min(128, sh), spx, rl))

    wl = ['; Heretic walls (generated by tools/heretic/heretic_art.py)', '',
          '_SKY1', 'DOOMIFF:WALLS/_SKY1', '', '_SKY2', 'DOOMIFF:WALLS/_SKY2', '']
    for t in walls:
        wl += [t, 'DOOMIFF:WALLS/' + t, '']
    wallno = {t: i + 2 for i, t in enumerate(walls)}
    tl = ['SKY1,128,128', ' _SKY1,0,0', '0', '', 'SKY2,128,128', ' _SKY2,0,0', '1', '']
    aliases = {}
    for name, (w, h, _) in texs.items():
        if name in ('SKY1', 'SKY2'):
            continue
        partner = switch_partner(name)
        head = f'{name},{w},{h}' + (f',{partner}' if partner in texs else '')
        if name in wallno:
            tl += [head, f' {name},0,0', str(wallno[name]), '']
        else:
            img = compose(hw, texs[name])
            cs = [hpal[c] for row in img for c in row if c >= 0] or [(0, 0, 0)]
            c = tuple(sum(x[i] for x in cs) / len(cs) for i in range(3))
            tgt = min(walls, key=lambda t: rgb_dist(c, avg[t]))
            aliases[name] = tgt
            tl += [head, tgt, '', '']
    for d in (SRC, BIN):
        open(os.path.join(d, 'WallList'), 'w', newline='\n').write('\n'.join(wl) + '\n')
    for fn in ('TextureList', 'TextureList2'):
        for d in (SRC, BIN):
            open(os.path.join(d, fn), 'w', newline='\n').write('\n'.join(tl) + '\n')
    rep += ['## Walls', '', f'{len(walls)} walls + sky (WallList limit in this engine build: none hit). '
            f'{len(aliases)} other Heretic textures alias to the nearest-colour wall.',
            'Masked (see-through) textures, removed from two-sided lines by the level converter: '
            + ', '.join(sorted(masked & used)), '']
    if bad:
        rep += ['Not power-of-2 width / too big (aliased): ' + ', '.join(bad), '']

    # ---- flats -----------------------------------------------------------
    fl = write_floorlist(BIN, hw, hpal, rl, remap)
    rep += ['## Flats', '', f'{len(fl) // 4} flats -> solid colours (FLOORLIST).', '']

    # ---- images ----------------------------------------------------------
    sprites = hw.between(('S_START', 'SS_START'), ('S_END', 'SS_END'))
    src_list = open(os.path.join(FSRC, 'ImageList'), 'rb').read().decode('latin-1').replace('\r', '').split('\n')
    out_list, done, kept, i = [], [], [], 0
    while i < len(src_list):
        line = src_list[i]
        s = line.strip()
        if s and not s.startswith(';') and not s.startswith('<') and i + 1 < len(src_list) \
                and ':' in src_list[i + 1]:
            out_list += [s, src_list[i + 1]]
            names = [s] + (BARREL_EXP if s == 'BAR1B0' else [])
            if s == 'BAR1B0':
                for n in BARREL_EXP:
                    out_list += ['', n, 'RLART:IMAGES/' + n]
            for n in names:
                dst = os.path.join(ART, 'IMAGES', n)
                m = IMAGE_MAP.get(n)
                if m:
                    lump, opt = (m if isinstance(m, tuple) else (m, None))
                    w, h, lo, to, pxd = patch_pixels(sprites[lump])
                    lift = max(0, to - h) if opt == 'lift' else 0
                    H = h + lift
                    px = [0] * (w * H)
                    for (x, y), c in pxd.items():
                        if 0 <= y < h:
                            px[y * w + x] = remap[c]
                    if lift:                                  # anchor pixel keeps the lift
                        px[(H - 1) * w + w // 2] = remap[0]
                    open(dst, 'wb').write(ilbm(w, H, px, rl))
                    done.append(f'{n}<-{lump}')
                else:
                    im = ILBM.read(open(os.path.join(FART, 'IMAGES', n), 'rb').read())
                    im.pixels = bytes(doom_to_new[c] for c in im.pixels)
                    im.cmap = rl
                    open(dst, 'wb').write(im.write())
                    kept.append(n)
            i += 2
            continue
        out_list.append(line)
        i += 1
    open(os.path.join(SRC, 'ImageList'), 'w', newline='\n').write('\n'.join(out_list))
    rep += ['## Images', '', f'{len(done)} slots now Heretic sprites; {len(kept)} Doom images kept '
            '(re-quantised; actors/items not in shareware E1): ' + ', '.join(kept), '']

    if a.report:
        open(a.report, 'w', encoding='utf-8').write('\n'.join(rep) + '\n')
    print('\n'.join(rep))


if __name__ == '__main__':
    main()
