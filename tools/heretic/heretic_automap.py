"""Automap colours for Heretic's palette, and room for more visible floors/ceilings.

* The automap's line colours were still Doom palette numbers, which are black or nearly black in Heretic's
  palette. They now point at the nearest colours of the locked Heretic palette (palette_lock.json).
* The engine lists the visible floors/ceilings of each picture strip without checking for the end of the
  list (40). From a few places in E1M6 part 2 there are more, which overwrote the wall data behind the
  list and froze the game. The list now holds 56, and a full list leaves the farthest one out.

The automap's text uses rlfont: run RL:make/art/rlfont after heretic_art.py (heretic_menus.job and
heretic_automap.job do), or the level name is drawn with an outdated font.

Patches heretic-fx in place (idempotent; originals backed up once to build/heretic/asm_backup_automap/).
Run last, then tools/amiga/jobs/heretic_automap.job.

usage: py tools/heretic/heretic_automap.py --fx heretic-fx
"""
import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import heretic_cheats_asm as ca  # noqa: E402  (Src helper)

ca.BACKUP = os.path.join(ca.ROOT, 'build', 'heretic', 'asm_backup_automap')

MAX_FLOORS = 56
COLOURS = {                     # palette slot (locked palette)
    'Red': 0xa7,                # solid walls
    'Brown': 0x9b,              # floor height change
    'Yellow': 0x8f,             # ceiling height change
    'Blue': 0xe7,               # secrets
    'Gray': 0x15,               # not seen yet (map revealed)
    'Green': 0x73,              # objects (same slot as Doom's)
}
NEW_FLOOR = (';\n;\t>>>   CREATE A NEW FLOOR/CEILING   <<<\n;\n_RLAF4000\n'
             '\tmove\tr0,(<TRFloorsEnd)\t\t; Get Pointer to End of FloorsData\n')


def patch(fx):
    out = []
    s = ca.Src(fx, 'rlautomap.a')
    for name, slot in COLOURS.items():
        s.t, n = re.subn(rf'(?m)^(amColour{name}\t+equ\t)\$[0-9a-f]+', rf'\g<1>${slot:02x}', s.t)
        assert n == 1, name
    out.append(s)

    s = ca.Src(fx, 'rlram7.a')
    s.sub('_RLFloors\t\tds.b\t(MaxRLVFloors*rlfdSize)\t\t; Floors/Ceilings\n',
          f'_RLFloors\t\tds.b\t({MAX_FLOORS}*rlfdSize)\t\t; Floors/Ceilings (Heretic: was 40)\n')
    out.append(s)

    s = ca.Src(fx, 'rltracef.a')
    s.sub(NEW_FLOOR,
          '_RLAF3900\t\t\t\t\t; Heretic: list full, no floor/ceiling here\n'
          '\tibt\trFloorCeilingPtr,#0\n\tjmp\tr11\n\tnop\n' + NEW_FLOOR +
          '\tiwt\tr1,#<_RLWalls\t\t\t; Heretic: floors list full?\n'
          '\tcmp\tr1\n\tbcs\t_RLAF3900\t\t\t; Yes\n\tnop\n')
    out.append(s)

    now = time.time()
    for s in out:
        s.save()
        os.utime(s.path, (now, now))           # smake rebuilds by date
        print('patched', s.name)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--fx', default=os.path.join(ca.ROOT, 'heretic-fx'))
    patch(os.path.abspath(ap.parse_args().fx))
