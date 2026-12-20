"""Python MKWALL: Randy Linden's wall/image strip packer (HD/source/mkwall*.asm), byte-exact.

Same inputs and outputs as `mkwall -v` (walls) and `mkwall -v -i -c` (images) on the Amiga, in
seconds instead of ~100 minutes. The Amiga version searches every bank byte by byte; this one finds
the same answer with substring searches:

  * strips: each column bottom-up. Walls: PackBits-style runs (BuildWallStrip2); walls #0/#1 (the
    skies) raw. Images (-c): unique / 00,-n,colour repeat / 00,n skip, 00,00 end (BuildImageStrip).
  * FindWallImageStrip, banks 63..0 then offsets high..low:
      - a full copy of the strip anywhere in a bank's data -> reuse it (first in that order),
      - else the longest tail-of-bank == head-of-strip overlap (ties: higher bank) -> write there,
      - else append to the first bank (0..63) with room. A strip may not cross $8000 in its bank.
  * pictures are cropped to their right-most / bottom-most non-zero pixel (no left/top crop).

Outputs (as MKWALL): RLDATA:WALLS/WALLS.TBL, WALLS.DAT, WALLS.DEFxx  |  RLDATA:IMAGES/IMAGES.TBL,
IMAGES.DAT, IMAGES.DEFxx (only the bytes added after the walls), RLDATA:WALLIMG/BANKxx.DEF,
RL:rlwallimgdef0-3.a, and the walltext/imgtext log in HD:source.

usage: py -I tools/heretic/mkwall.py --fx heretic-fx walls|images|both [--out DIR] [--list FILE]
  --out DIR   write every output under DIR (flat) instead of the tree (for comparisons)
"""
import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'heretic'))
from iff import ILBM  # noqa: E402

ASSIGNS = {'DOOMIFF': 'HD2/DOOM/1.666/IFF', 'RLART': 'HD2/REALITY2/ART', 'RLDATA': 'HD2/REALITY2/DATA',
           'RL': 'HD3/REALITY', 'DOOMDATA': 'HD2/DOOM/1.666/WAD.DATA', 'RL2': 'HD2/REALITY2'}
BANK_MAX = 0x8000
# mkwall2.asm WallBankSizes: -1 = bank not usable
UNUSABLE = {0x00} | set(range(0x0E, 0x18))


def amiga_path(fx, p):
    dev, _, rest = p.partition(':')
    return os.path.join(fx, ASSIGNS[dev.upper()], *rest.split('/'))


def parse_list(text):
    """DoMakeWall's list scanner: blank lines, ';' comments, '<' ... '>' skips, name + file lines."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == '\n':
            i += 1
        elif c == '<':
            j = text.find('>', i + 1)
            if j < 0:
                break
            i = j + 1
        elif c == ';':
            j = text.find('\n', i)
            if j < 0:
                break
            i = j + 1
        else:
            j = text.find('\n', i)
            if j < 0:
                break
            k = text.find('\n', j + 1)
            if k < 0:
                break
            out.append((text[i:j], text[j + 1:k]))
            i = k + 1
    return out


def load_picture(path):
    im = ILBM.read(open(path, 'rb').read())
    w, h = min(im.w, 320), min(im.h, 256)
    rows = [im.pixels[y * im.w:y * im.w + w] for y in range(h)]
    right = next(x for x in range(w - 1, -1, -1) if any(r[x] for r in rows)) + 1
    bottom = next(y for y in range(h - 1, -1, -1) if any(rows[y][:right])) + 1
    return rows, right, bottom


def wall_strip(src):
    """BuildWallStrip2 (CAS1-CAS8)."""
    out, end, ip, iq = bytearray(), len(src), 0, 0
    while True:
        # CAS1: literal run
        pt = iq
        ch = src[iq]; iq += 1
        if iq == end:                                   # CAS5
            out.append(iq - ip); out += src[ip:iq]
            return bytes(out)
        if iq - ip == 127:                              # CAS6
            out.append(iq - ip); out += src[ip:iq]; ip = iq
            continue
        if src[iq] != ch:
            continue
        # CAS2: at least a 2-byte repeat
        ch = src[iq]; iq += 1
        if iq == end:
            break                                       # CAS7
        if iq - ip == 128:                              # CAS6
            out.append(iq - ip); out += src[ip:iq]; ip = iq
            continue
        if src[iq] != ch:
            continue
        # CAS3: replicate run
        while True:
            ch = src[iq]; iq += 1
            if iq == end:
                break
            if iq - ip == 128 or src[iq] != ch:
                break
        if iq == end:
            break                                       # CAS7
        # CAS4: dump literal/repeat and continue
        if pt - ip:
            out.append(pt - ip); out += src[ip:pt]
        out.append((pt - iq) & 0xFF); out.append(ch)
        ip = iq
    # CAS7: literal / repeat dump and finish
    if pt - ip:
        out.append(pt - ip); out += src[ip:pt]
    out.append((pt - iq) & 0xFF); out.append(ch)
    return bytes(out)


def image_strip(px):
    """BuildImageStrip with ImageComp (-c): px bottom-up."""
    out, d2, k, n = bytearray(), -1, 0, len(px)
    state, c = 'U', None
    while True:
        if state == 'U':                                # BIS300
            c = px[k]
            if c == d2:
                state = 'R'                             # BIS400
                out[-1] = 0x00; out.append(0xFE); out.append(d2)
                k += 1                                  # BIS440 dbf
                if k == n:
                    if out[-2] == 0xFE:
                        del out[-3:]; out += bytes((d2, d2))
                    return bytes(out)
                continue
            state = 'S?'
        if state == 'R':                                # BIS420
            c = px[k]
            if c == d2:
                out[-2] = (out[-2] - 1) & 0xFF
                k += 1
                if k == n:
                    if out[-2] == 0xFE:
                        del out[-3:]; out += bytes((d2, d2))
                    return bytes(out)
                continue
            if out[-2] == 0xFE:                         # BIS480
                del out[-3:]; out += bytes((d2, d2))
            state = 'S?'
        if state == 'S?':                               # BIS340
            if c == 0:
                out += b'\x00\x00'                      # BIS600
                k += 1                                  # BIS680
                while k < n:
                    out[-1] = (out[-1] + 1) & 0xFF      # BIS620
                    c = px[k]
                    if c:
                        break
                    k += 1
                if k == n:
                    out[-1] = 0                         # end of strip
                    return bytes(out)
            d2 = c                                      # BIS380
            out.append(c)
            k += 1
            if k == n:
                return bytes(out)
            state = 'U'


class Banks:
    def __init__(self):
        self.data = [bytearray() for _ in range(64)]
        self.old = [0] * 64
        self.stats = [0, 0, 0]                          # new, old, partial (per picture)

    def find(self, strip):
        """FindWallImageStrip -> (bank, offset)."""
        L = len(strip)
        for b in range(63, -1, -1):
            if b in UNUSABLE:
                continue
            o = self.data[b].rfind(strip)
            if o >= 0:
                self.stats[1] += 1
                return b, o
        best_m, best_b = 0, -1
        last = {}
        for k in range(L - 1):                          # positions m-1 of each byte value (m <= L-1)
            last.setdefault(strip[k], []).append(k + 1)
        for b in range(63, -1, -1):
            d = self.data[b]
            if b in UNUSABLE or not d:
                continue
            size = len(d)
            for m in reversed(last.get(d[-1], ())):
                if m <= best_m:
                    break
                if m > size or size - m + L > BANK_MAX:
                    continue
                if d[size - m:] == strip[:m]:
                    best_m, best_b = m, b
                    break
        if best_b >= 0:
            self.stats[2] += 1
            d = self.data[best_b]
            o = len(d) - best_m
            d[o:] = strip
            return best_b, o
        for b in range(64):
            if b in UNUSABLE:
                continue
            if len(self.data[b]) + L <= BANK_MAX:
                self.stats[0] += 1
                o = len(self.data[b])
                self.data[b] += strip
                return b, o
        raise SystemExit('MKWALL: out of bank space')


def make(fx, kind, out_dir=None, list_file=None):
    images = kind == 'images'
    src = os.path.join(fx, 'HD', 'source')
    lst = list_file or os.path.join(src, 'ImageList' if images else 'WallList')
    entries = parse_list(open(lst, 'rb').read().decode('latin-1'))
    dat_dir = out_dir or os.path.join(fx, ASSIGNS['RLDATA'])
    sub = (lambda s: out_dir) if out_dir else (lambda s: os.path.join(dat_dir, s))
    banks = Banks()
    if images:                                          # LoadWalls
        for b in range(64):
            if b in UNUSABLE:
                continue
            p = os.path.join(sub('WALLS'), 'WALLS.DEF%02X' % b)
            if os.path.exists(p):
                banks.data[b] = bytearray(open(p, 'rb').read())
                banks.old[b] = len(banks.data[b])
    table, data = bytearray(), bytearray()
    log = ['MKWALL 3.6 Make WALL/IMAGE Data (Python)', '']
    tot_px = tot_used = 0
    for idx, (name, fname) in enumerate(entries):
        rows, w, h = load_picture(amiga_path(fx, fname))
        table += struct.pack('<H', len(data))
        data += bytes((h & 0xFF, (w if images else w - 1) & 0xFF))
        banks.stats = [0, 0, 0]
        used0 = sum(len(d) for d in banks.data)
        for x in range(w):
            col = bytes(rows[y][x] for y in range(h - 1, -1, -1))
            if images:
                strip = image_strip(col)
            else:
                strip = col if idx < 2 else wall_strip(col)
            b, o = banks.find(strip)
            data += struct.pack('<HB', o | 0x8000, b)
        used = sum(len(d) for d in banks.data) - used0
        tot_px += w * h
        tot_used += used
        log += [f'Processing {"Image" if images else " Wall"} #{idx:03d}  <{name}>', f'File PathName          <{fname}>',
                f'Dimensions             ({w}X,{h}Y)',
                f'{banks.stats[0]} New, {banks.stats[1]} Old, {banks.stats[2]} Partial',
                f'{w * h} Pixels, {used} PixelsUsed, {used * 100 // (w * h)}%', '']
    log.append(f'TOTALS: {tot_px} Pixels, {tot_used} Pixels Used, {tot_used * 100 // max(1, tot_px)}%')
    # SaveWalls
    base = 'IMAGES' if images else 'WALLS'
    if not out_dir:                                     # make/walls, make/images: delete stale bank files
        stale = [('IMAGES', 'IMAGES.DEF'), ('WALLIMG', 'BANK')] + ([] if images else [('WALLS', 'WALLS.DEF')])
        for d, pre in stale:
            p = sub(d)
            for f in os.listdir(p) if os.path.isdir(p) else ():
                u = f.upper()
                if u.startswith(pre) and (len(u) == len(pre) + 2 if pre.endswith('DEF') else u.endswith('.DEF')):
                    os.remove(os.path.join(p, f))
    d_out = sub(base)
    os.makedirs(d_out, exist_ok=True)
    open(os.path.join(d_out, base + '.TBL'), 'wb').write(table)
    open(os.path.join(d_out, base + '.DAT'), 'wb').write(data)
    wimg = sub('WALLIMG')
    os.makedirs(wimg, exist_ok=True)
    rl = out_dir or os.path.join(fx, ASSIGNS['RL'])
    srcs = ['', '', '', '']
    for b in range(64):
        d = banks.data[b]
        if b in UNUSABLE or not d:
            continue
        bank_file = 'RLDATA:WALLIMG/BANK%02X.DEF' % b
        org = (b << 16) | 0x8000
        load = ((org >> 1) & 0xFFFF8000) | 0x80000000
        srcs[b // 16] += f'\tSECTION\tWALLIMGDEF{b:02X},LOAD=${load:08X},ORG=${org:08X}\n\tIMAGE\t{bank_file}\n'
        open(os.path.join(wimg, 'BANK%02X.DEF' % b), 'wb').write(d)
        new = d[banks.old[b]:] if images else d
        if new:
            open(os.path.join(d_out, base + '.DEF%02X' % b), 'wb').write(new)
    for k, t in enumerate(srcs):
        for d in ((rl,) if out_dir else (rl, src)):     # the art job copied RL:rlwallimgdef#?.a to HD:source
            open(os.path.join(d, f'rlwallimgdef{k}.a'), 'wb').write(t.encode('latin-1'))
    if not out_dir:
        os.utime(os.path.join(src, 'rlimages.a' if images else 'rlwalls.a'))
    open(os.path.join(out_dir or src, 'imgtext' if images else 'walltext'), 'w').write('\n'.join(log) + '\n')
    print(f'{base}: {len(entries)} pictures, {tot_px} pixels, {tot_used} bytes used')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('kind', choices=('walls', 'images', 'both'))
    ap.add_argument('--fx', required=True)
    ap.add_argument('--out')
    ap.add_argument('--list')
    a = ap.parse_args()
    for k in (('walls', 'images') if a.kind == 'both' else (a.kind,)):
        make(a.fx, k, a.out, a.list)


if __name__ == '__main__':
    main()
