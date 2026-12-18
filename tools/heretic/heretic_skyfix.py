"""Lay the sky out the way the renderer reads it, directly in MKWALL's packed output.

rldrawf.a/rldrawf2.a address the E1 sky arithmetically: bank $01, $8000 + column*128 + (127-y),
wrapping inside $8000-$BFFF. MKWALL instead packs every wall strip by overlapping it with the tail
of the previous one, so the sky's columns drift (13 bytes by the last column) and show as seams.
This script, run after MKWALL (walls + images), rewrites:
  BANK01.DEF  $8000-$BFFF = the sky, 128 strips of 128 bytes, each stored bottom-up
  WALLS.DAT   strip pointers of walls 0/1 (SKY1/SKY2) -> $8000 + column*128
  any other wall strip that started inside $8000-$BFFF is copied first to free space at the end of
  the last WALLIMG bank and repointed (normally one strip: the next wall began at $BFF3).
Idempotent. Afterwards touch rlwalls.a / rlwallimgdef0.a / rlwallimgdef1.a and smake rl.

usage: py tools/heretic/heretic_skyfix.py --fx heretic-fx
"""
import argparse
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from iff import ILBM  # noqa: E402

SKY_LO, SKY_HI = 0x8000, 0xC000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--fx', required=True)
    a = ap.parse_args()
    D = os.path.join(a.fx, 'HD2', 'REALITY2', 'DATA')
    wimg = os.path.join(D, 'WALLIMG')
    tbl = open(os.path.join(D, 'WALLS', 'WALLS.TBL'), 'rb').read()
    dat = bytearray(open(os.path.join(D, 'WALLS', 'WALLS.DAT'), 'rb').read())
    offs = [struct.unpack_from('<H', tbl, i)[0] for i in range(0, len(tbl), 2)]
    banks = sorted(f for f in os.listdir(wimg) if f.upper().startswith('BANK') and f.upper().endswith('.DEF'))
    data = {int(f[4:6], 16): bytearray(open(os.path.join(wimg, f), 'rb').read()) for f in banks}
    names = {int(f[4:6], 16): f for f in banks}

    def strips(n):
        o = offs[n]
        return [(o + 2 + 3 * s,) + struct.unpack_from('<HB', dat, o + 2 + 3 * s) for s in range(dat[o + 1] + 1)]

    sky_walls = [0, 1]
    for n in sky_walls:
        assert dat[offs[n]] == 128 and dat[offs[n] + 1] == 127, 'wall %d is not a 128x128 sky' % n
    # 1. move any other strip that starts inside the sky block out of the way
    spare = max(data)
    moved = 0
    for n in range(len(offs)):
        if n in sky_walls:
            continue
        h = dat[offs[n]]
        for p, addr, bank in strips(n):
            if bank == 1 and SKY_LO <= addr < SKY_HI:
                src = data[1][addr - 0x8000:addr - 0x8000 + h]
                assert len(src) == h
                new = 0x8000 + len(data[spare])
                assert new + h <= 0x10000, 'no room in bank %02X' % spare
                data[spare] += src
                struct.pack_into('<HB', dat, p, new, spare)
                moved += 1
    # sanity: nothing else may still overlap the block
    for n in range(len(offs)):
        if n not in sky_walls:
            h = dat[offs[n]]
            for p, addr, bank in strips(n):
                assert not (bank == 1 and addr < SKY_HI and addr + h > SKY_LO), (n, hex(addr))
    # 2. the sky itself, column-major, each column stored bottom-up
    im = ILBM.read(open(os.path.join(a.fx, 'HD2', 'DOOM', '1.666', 'IFF', 'WALLS', '_SKY1'), 'rb').read())
    px = np.frombuffer(im.pixels, np.uint8).reshape(im.h, im.w)
    assert px.shape == (128, 128)
    data[1][0:0x4000] = px[::-1, :].T.tobytes()
    for n in sky_walls:
        for c, (p, _, _) in enumerate(strips(n)):
            struct.pack_into('<HB', dat, p, 0x8000 + c * 128, 1)
    for b, buf in data.items():
        open(os.path.join(wimg, names[b]), 'wb').write(buf)
    open(os.path.join(D, 'WALLS', 'WALLS.DAT'), 'wb').write(dat)
    print('sky laid out at $01:8000; %d strip(s) moved to bank %02X' % (moved, spare))


if __name__ == '__main__':
    main()
