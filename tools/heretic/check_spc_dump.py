"""Compare a Mesen APU RAM dump (tools/mesen/shots.lua "spc" action) with the built music blob.

usage: py tools/heretic/check_spc_dump.py <music dir> <f#####_spcram.bin> [<f#####_dsp.bin>]

Reports which song module is resident (bytes of each module's upload that match) and,
if a DSP register dump is given, which voices are sounding (ENVX > 0) and their sources.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from snes_music import Blob  # noqa: E402


def main():
    blob = Blob.load(sys.argv[1])
    ram = open(sys.argv[2], 'rb').read()
    rows = []
    for m in range(0, 21):
        try:
            blocks = blob.module_blocks(m)
        except Exception:
            continue
        tot = sum(len(b) for _, b in blocks)
        if not tot:
            continue
        same = sum(sum(1 for i, x in enumerate(b) if ram[(a + i) & 0xFFFF] == x) for a, b in blocks)
        rows.append((same / tot, m, same, tot))
    rows.sort(reverse=True)
    for r, m, same, tot in rows[:4]:
        print('module %2d  %6d/%6d bytes match (%.1f%%)' % (m, same, tot, 100 * r))
    if len(sys.argv) > 3:
        dsp = open(sys.argv[3], 'rb').read()
        on = []
        for v in range(8):
            envx, srcn, vl, vr = dsp[v * 16 + 8], dsp[v * 16 + 4], dsp[v * 16], dsp[v * 16 + 1]
            on.append('v%d src%02X env%02X vol%02X/%02X' % (v, srcn, envx, vl, vr))
        print('MVOL %02X/%02X EVOL %02X/%02X FLG %02X' % (dsp[0x0C], dsp[0x1C], dsp[0x2C], dsp[0x3C], dsp[0x6C]))
        print('\n'.join(on))
        print('sounding voices:', sum(1 for v in range(8) if dsp[v * 16 + 8]))


if __name__ == '__main__':
    main()
