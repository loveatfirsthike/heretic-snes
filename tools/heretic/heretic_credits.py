"""Credits screen (replaces the DOOM-FX legal page, shown before the Raven logo).

credits.txt holds two 31-column lists split by '|' (Heretic 1994 | Reality Engine / DOOM-FX).
They are drawn side by side on a 64x28 grid in real hi-res (Mode 5, 512x224): each cell is
8 hi-res pixels wide (4 normal pixels) and 8 tall. Glyphs are Heretic's small font (FONTA),
recoloured to the HUD's gold ramp and fitted to the 8x8 cell (font line box rows 1-8).

Mode 5 tiles are 16x8 (map entry N = tiles N and N+1), so the rendered screen is cut into
unique 16x8 pairs. Output: HD/source/rlcredits.i (palette, pair tiles, 32x28 map) and a patched
legal.a that shows it in Mode 5 until a button is pressed or ~8 s pass.

usage: py tools/heretic/heretic_credits.py HERETIC/HERETIC1.WAD --fx heretic-fx
       --fork DOOM-FX-master/DOOM-FX-master_community_fork [--credits credits.txt] [--preview out.png]
"""
import argparse
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
from heretic_art import Wad                       # noqa: E402
from heretic_hud import lump_rgba, lum            # noqa: E402

COLS, ROWS, TOP = 64, 28, 1            # 26 text rows start at row 1 (row 0 / 27 blank: overscan)
HOLD_FRAMES = 8 * 60                    # max display time; any button skips


def credit_rows(path):
    rows = []
    for ln in open(path, encoding='latin-1').read().replace('\r', '').split('\n'):
        if not ln.strip():
            continue
        assert '|' in ln and ln.index('|') == 32, repr(ln)
        left, right = ln[:32].rstrip(), ln[33:].rstrip()
        left, right = (s[:31] if set(s) == {'-'} else s for s in (left, right))   # rule lines: 31 dashes
        assert len(left) <= 31 and len(right) <= 31, repr(ln)
        rows.append(left.ljust(31) + '  ' + right)
    assert len(rows) <= ROWS - 2 * TOP, len(rows)
    return rows


def gold_ramp(w, hpal):
    cols = set()
    for d in range(10):
        a, _, _ = lump_rgba(w, 'IN%d' % d, hpal)
        cols |= {tuple(int(v) for v in c) for c in a[a[..., 3] > 0][:, :3]}
    cols = sorted(cols, key=lambda c: lum(c))
    return np.array(cols, dtype=float)


# The shareware FONTA '&' is a placeholder block: a hand-drawn one in the same style
# ('#' body, '+' mid tone, 'o' outline; 10-row line box like the font, baseline at row 8).
AMPERSAND = ['.ooo....', 'o###o...', 'o#oo#o..', 'o#oo#o..', '.o##o.o.',
             'o#o#o##o', 'o#oo##o.', 'o#oo##o.', '.o##oo#o', '..oo..o.']
LINE_ROWS = slice(1, 9)                  # rows of the font's 10-row line box kept in the 8-row cell


def glyph(w, hpal, ch, gold):
    """FONTA glyph -> 8x8 cell of gold-ramp indices (-1 = clear), no scaling: the glyph sits in
    the font's 10-row line box at its patch top offset, rows 1-8 are kept; 9-wide glyphs lose
    their right outline column."""
    box = np.full((10, 9), -1.0)
    if ch == '&':
        tone = {'#': 220.0, '+': 150.0, 'o': 40.0}
        for y, row in enumerate(AMPERSAND):
            for x, c in enumerate(row):
                if c in tone:
                    box[y, x] = tone[c]
    else:
        a, lo, to = lump_rgba(w, 'FONTA%02d' % (ord(ch) - 32), hpal)
        m = a[..., 3] > 0
        L = np.where(m, lum(a[..., :3]), -1.0)
        h, wd = L.shape
        y0 = -to
        hh = min(h, 10 - y0)
        box[y0:y0 + hh, :min(wd, 9)] = L[:hh, :9]
    L = box[LINE_ROWS, :8]
    gl = lum(gold)
    out = np.full((8, 8), -1, dtype=int)
    on = L >= 0
    if on.any():
        lo_, hi_ = L[on].min(), L[on].max()
        t = (L[on] - lo_) / max(1.0, hi_ - lo_)
        tg = gl.min() + (0.25 + 0.75 * t) * (gl.max() - gl.min())
        out[on] = np.abs(gl[None, :] - tg[:, None]).argmin(1)
    return out


def render(rows, w, hpal):
    gold = gold_ramp(w, hpal)
    if len(gold) > 15:                                   # 15 colours max (slot 0 = black)
        gold = gold[np.linspace(0, len(gold) - 1, 15).round().astype(int)]
    img = np.zeros((ROWS * 8, COLS * 8), dtype=int)      # palette index 0 = black, 1.. = gold ramp
    cache = {}
    for r, text in enumerate(rows):
        for c, ch in enumerate(text):
            if ch == ' ':
                continue
            if ch not in cache:
                cache[ch] = glyph(w, hpal, ch, gold)
            g = cache[ch]
            y0, x0 = (TOP + r) * 8, c * 8
            sub = img[y0:y0 + 8, x0:x0 + 8]
            sub[g >= 0] = g[g >= 0] + 1
    return img, gold


def snes_rgb(c):
    r, g, b = (int(v) >> 3 for v in c)
    return r | (g << 5) | (b << 10)


def tile_bytes(t):
    b = []
    for planes in ((0, 1), (2, 3)):
        for y in range(8):
            for p in planes:
                b.append(sum(((int(t[y, x]) >> p) & 1) << (7 - x) for x in range(8)))
    return b


def build_include(img, gold, path):
    pairs, index, mp = [], {}, []
    for ty in range(ROWS):
        for tx in range(COLS // 2):
            blk = img[ty * 8:ty * 8 + 8, tx * 16:tx * 16 + 16]
            key = blk.tobytes()
            if key not in index:
                index[key] = len(pairs)
                pairs.append(blk)
            mp.append(index[key] * 2)                    # tile N (left) + N+1 (right)
    assert len(pairs) * 2 <= 1024, len(pairs)
    lines = [';', ';\tGenerated by tools/heretic/heretic_credits.py from credits.txt: Mode 5 credits screen', ';',
             'CreditsRGB']
    pal = [0] + [snes_rgb(c) for c in gold]
    pal += [0] * (16 - len(pal))
    lines.append('\tdc.w\t' + ','.join('$%04x' % v for v in pal))
    lines.append('CreditsRGBL\tequ\t*-CreditsRGB')
    lines.append('CreditsMap')
    for i in range(0, len(mp), 16):
        lines.append('\tdc.w\t' + ','.join('$%04x' % v for v in mp[i:i + 16]))
    lines.append('CreditsMapL\tequ\t*-CreditsMap')
    lines.append('CreditsDef')
    for blk in pairs:
        for half in (blk[:, :8], blk[:, 8:]):
            lines.append('\tdc.b\t' + ','.join('$%02x' % v for v in tile_bytes(half)))
    lines.append('CreditsDefL\tequ\t*-CreditsDef')
    open(path, 'wb').write(('\n'.join(lines) + '\n').encode('latin-1'))
    return len(pairs)


LEGAL_OLD_START = """	mode	'AX'
	stz	RGBData+(0*2)
	lda	#%000000000000111
	sta	RGBData+(7*16*2)+(7*2)
	lda	#%000000000011111
	sta	RGBData+(7*16*2)+(11*2)
	mode	'a!'
	lda	#$80				; Transfer RGB Palette to CGRAM
	sta	RGBXfer
	lda	#1				; Mode1 BG1:8x8
	sta	BGMODE
"""
LEGAL_NEW_START = """	mode	'AX!'
	ldx	#(CreditsRGBL-2)		; Heretic credits: gold palette (BG palette 0)
LGL100
	lda	>CreditsRGB,x
	sta	RGBData,x
	dex
	dex
	bpl	LGL100
	mode	'a!'
	lda	#$80				; Transfer RGB Palette to CGRAM
	sta	RGBXfer
	lda	#5				; Mode5 (hi-res 512) BG1:8x8 (16x8 tiles)
	sta	BGMODE
"""
LEGAL_OLD_MID = """	lda	#%00001000			; PseudoH512, 224Lines
	sta	SETINI
	lda	#%00000010			; Colour Add Enable
	sta	CGSWSEL
	lda	#%01000001			; Add 1/2 Enable BG1
	sta	CGADSUB
	ldx	#$0101				; BG1 Only
	stx	TM
;
	ldx	#<LegalSText			; Show Legal Text
	lda	#^LegalSText
	jsl	SystemText
;
"""
LEGAL_NEW_MID = """	stz	SETINI				; 224 lines (Mode 5 is hi-res by itself)
	stz	CGSWSEL				; No colour maths
	stz	CGADSUB
	ldx	#$0101				; BG1 on main AND sub screen (hi-res halves)
	stx	TM
;
"""
LEGAL_OLD_WAIT = """	ifn	0
	jsl	InitNormalNMI
	mode	'A!'				; Display for 1 second
	ife	usePAL
	lda	#(60*1)-1
	endif
	ifn	usePAL
	lda	#(60*3)-1
	endif
LGL300
	wai
	dec	a
	bpl	LGL300
	endif
"""
LEGAL_NEW_WAIT = """	jsl	InitNormalNMI			; Heretic: hold the credits until a button
	mode	'AX!'				; is pressed (released first) or time runs out
	ldx	#%d
LGL200
	wai
	lda	JOY1
	and	#$fff0
	bne	LGL200
	ldx	#%d
LGL300
	wai
	lda	JOY1
	and	#$fff0
	bne	LGL400
	dex
	bpl	LGL300
LGL400
"""
LEGAL_OLD_XFER = """	dc.w	xftVRAM16		; Transfer TextFontDef to $0200W
	dc.4	TextFontDef
	dc.4	$0200
	dcb.w	3,0
	dc.w	xftEnd
"""
LEGAL_NEW_XFER = """	dc.w	xftVRAM16+xftRAW	; Heretic credits: 16x8 tile pairs to $0000W
	dc.4	CreditsDef
	dc.4	$0000
	dc.w	CreditsDefL
	dcb.w	2,0
	dc.w	xftVRAM16+xftRAW	; Map (32x28) to $2000W
	dc.4	CreditsMap
	dc.4	$2000
	dc.w	CreditsMapL
	dcb.w	2,0
	dc.w	xftEnd

	include	rlcredits.i
"""


def sub1(t, old, new, what):
    assert t.count(old) == 1, (what, t.count(old))
    return t.replace(old, new)


def patch_legal(t):
    t = sub1(t, LEGAL_OLD_START, LEGAL_NEW_START, 'palette/mode')
    t = sub1(t, LEGAL_OLD_MID, LEGAL_NEW_MID, 'setini/tm')
    t = sub1(t, LEGAL_OLD_WAIT, LEGAL_NEW_WAIT % (5 * 60, HOLD_FRAMES), 'wait')
    t = sub1(t, LEGAL_OLD_XFER, LEGAL_NEW_XFER, 'xfer')
    return t


def preview(img, gold, path):
    from PIL import Image
    pal = np.concatenate([[[0, 0, 0]], gold]).astype(np.uint8)
    rgb = pal[img]
    # TV aspect: a hi-res pixel is half as wide as tall -> show 512x448
    Image.fromarray(rgb).resize((COLS * 8, ROWS * 16), Image.NEAREST).save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('wad')
    ap.add_argument('--fx')
    ap.add_argument('--fork')
    ap.add_argument('--credits', default='credits.txt')
    ap.add_argument('--preview')
    a = ap.parse_args()
    w = Wad(a.wad)
    hpal = [tuple(w.by['PLAYPAL'][i * 3:i * 3 + 3]) for i in range(256)]
    rows = credit_rows(a.credits)
    img, gold = render(rows, w, hpal)
    if a.preview:
        preview(img, gold, a.preview)
    if a.fx:
        src = os.path.join(a.fx, 'HD', 'source')
        n = build_include(img, gold, os.path.join(src, 'rlcredits.i'))
        raw = open(os.path.join(a.fork, 'HD', 'source', 'legal.a'), 'rb').read().decode('latin-1')
        crlf = '\r\n' in raw
        t = patch_legal(raw.replace('\r\n', '\n'))
        if crlf:
            t = t.replace('\n', '\r\n')
        dst = os.path.join(src, 'legal.a')
        open(dst, 'wb').write(t.encode('latin-1'))
        now = time.time()
        os.utime(dst, (now, now))
        print('credits: %d rows, %d tile pairs (%d bytes of tiles)' % (len(rows), n, n * 64))


if __name__ == '__main__':
    main()
