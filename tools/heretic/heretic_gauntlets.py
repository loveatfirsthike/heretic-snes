"""Gauntlets of the Necromancer: no idle sound.

The Gauntlets sit in Doom's chainsaw slot, whose ready state (_RLReadyChainSaw) replays the chainsaw idle
sound every few frames while the weapon is held. Heretic has no idle sound for the Gauntlets (A_WeaponReady
plays nothing for them), so both ready states now use the plain _RLReadyWeapon. The attack sound is unchanged.

Patches heretic-fx in place (idempotent; original backed up once to build/heretic/asm_backup_gauntlets/).
Run after heretic_hudcode.py and heretic_gameplay.py (they rewrite rlweapons2.a from the fork), then
`smake rl` (relink.job).

usage: py tools/heretic/heretic_gauntlets.py --fx heretic-fx
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import heretic_cheats_asm as ca  # noqa: E402  (Src helper)

ca.BACKUP = os.path.join(ca.ROOT, 'build', 'heretic', 'asm_backup_gauntlets')


def patch(fx):
    s = ca.Src(fx, 'rlweapons2.a')
    for state in ('wsCHAINSAW', 'wsCHAINSAW1'):
        s.sub(f'\tdc.w\t<_RLReadyChainSaw\t\t; {state}\n',
              f'\tdc.w\t<_RLReadyWeapon\t\t\t; {state} (Heretic Gauntlets: no idle sound)\n')
    s.save()
    now = time.time()
    os.utime(s.path, (now, now))           # smake rebuilds by date
    print('patched', s.name)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--fx', default=os.path.join(ca.ROOT, 'heretic-fx'))
    patch(os.path.abspath(ap.parse_args().fx))
