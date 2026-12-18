"""Flag Heretic's 16-unit stairs in RIPDOOM's STAIRS output.

Heretic 106 (W1) and 107 (S1) raise stairs 16 units a step; Doom/DOOM-FX types 8/7 raise 8.
heretic_convert.py maps them to 8/7, RIPDOOM writes RLLEV:<map>/STAIRS, and this script sets bit 7
of the #Sectors byte of every entry whose tag belongs to a 106/107 line. The patched stair
handlers (heretic_gameplay.py, rlmove7.a _GStairs / rluse2.a _UStairs) read that bit.

STAIRS entry: tag.b, originX.w, originY.w, height.w, #sectors.b, sector.b * #sectors

Run after RIPDOOM, before smake (idempotent):
  py tools/heretic/heretic_stairs.py --wad HERETIC/HERETIC1.WAD --fx heretic-fx [--maps E1M1,...]
"""
import argparse
import os
import struct

STEP16 = (106, 107)


def map_lumps(wad, name):
    d = open(wad, 'rb').read()
    n, off = struct.unpack_from('<II', d, 4)
    dirs = [struct.unpack_from('<II8s', d, off + 16 * i) for i in range(n)]
    for i, (_, _, nm) in enumerate(dirs):
        if nm.rstrip(b'\0').decode() == name:
            return {dirs[i + j][2].rstrip(b'\0').decode(): d[dirs[i + j][0]:dirs[i + j][0] + dirs[i + j][1]]
                    for j in range(1, 11)}
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--wad', required=True)
    ap.add_argument('--fx', required=True)
    ap.add_argument('--maps', default='E1M1,E1M2,E1M3,E1M4,E1M5,E1M6,E1M7,E1M8,E1M9')
    a = ap.parse_args()
    for m in a.maps.split(','):
        lumps = map_lumps(a.wad, m)
        L = lumps['LINEDEFS']
        tags = {struct.unpack_from('<H', L, i + 8)[0] for i in range(0, len(L), 14)
                if struct.unpack_from('<H', L, i + 6)[0] in STEP16}
        path = next((os.path.join(r, f) for r, _, fs in os.walk(os.path.join(a.fx, 'HD2', 'REALITY2', 'LEVELS', m))
                     for f in fs if f.upper() == 'STAIRS' and os.path.basename(r).upper() == m), None)
        if not path:
            print(f'{m}: no STAIRS file')
            continue
        d = bytearray(open(path, 'rb').read())
        p, flagged, total = 0, 0, 0
        while p < len(d):
            tag, cnt = d[p], d[p + 7]
            n = cnt & 0x7F
            assert n and p + 8 + n <= len(d), (m, p)
            want = tag in tags
            d[p + 7] = n | (0x80 if want else 0)
            flagged += want
            total += 1
            p += 8 + n
        assert p == len(d)
        open(path, 'wb').write(d)
        print(f'{m}: {total} stair entries, {flagged} flagged 16-unit (tags {sorted(tags) or "-"})')


if __name__ == '__main__':
    main()
