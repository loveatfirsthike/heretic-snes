"""Simplified Tome of Power (inventory item 4).

Using a Tome from the inventory (Select + Use) powers up every weapon for 40 s (Heretic's WPNLEV2TICS):
  - double damage: the hit's damage multiplier is doubled (rlweapons3.a, before _RLDamageObjectMR)
  - double fire rate: weapon state timers run twice as fast (rlweapons2.a _RLDoWeaponState)
The Tome pickup (map thing 86 -> engine Berserk slot) now goes into the inventory instead of Berserk.

Patches heretic-fx in place (idempotent; originals backed up once to build/heretic/asm_backup_tome/).
Run after heretic_hudcode.py and heretic_gameplay.py (they rewrite these files from the fork), then
`smake rl` (relink.job). Touch the patched .a files so smake rebuilds them.

usage: py tools/heretic/heretic_tome.py --fx heretic-fx
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import heretic_cheats_asm as ca  # noqa: E402  (Src helper)

ca.BACKUP = os.path.join(ca.ROOT, 'build', 'heretic', 'asm_backup_tome')
DURATION = 40 * 60          # VBlanks (NTSC): 40 s, as Heretic PC
MARK = 'Heretic Tome'


def patch(fx):
    out = []
    # ---- timer in GSU RAM7B (RAM7A short page is full) ------------------------------------------
    s = ca.Src(fx, 'rlram7.a')
    s.after('InvRet\t\t\tds.w\t1\t\t; _RLInvUse return address\n',
            f'TomeCount\t\tds.w\t1\t\t; {MARK} of Power countdown (VBlanks)\n', 'TomeCount')
    out.append(s)

    # ---- cleared with the other powerups at level start / respawn -----------------------------
    s = ca.Src(fx, 'rlplayer.a')
    s.after('\tsta\tBerserkCount\n', f'\tsta\tTomeCount\t\t\t; {MARK}: none\n', 'TomeCount')
    out.append(s)

    s = ca.Src(fx, 'rlplayer2.a')
    # pickup -> inventory item 4
    s.before('_IInvTorch\n\tibt\tr4,#3\n',
             '_IInvTome\n\tibt\tr4,#4\n\tbra\t_IInvAdd\n\tnop\n', '_IInvTome')
    # use
    s.sub('\tiwt\tr15,#<_RLIU990\t\t\t; Tome/Time Bomb: later\n\tnop\n',
          '\tdec\tr0\n\tbmi\t_RLIUTome\n\tnop\n'
          '\tiwt\tr15,#<_RLIU990\t\t\t; Time Bomb: later\n\tnop\n'
          f'_RLIUTome\n\tmove\tr1,#<TomeCount\t\t; {MARK}: #VBlanks\n'
          f'\tmove\tr0,#{DURATION}\n\tstw\t(r1)\n\tbra\t_RLIU800\n\tnop\n')
    # countdown with the other powerups (R2 = #VBlanks this frame)
    s.before('_RLP43000\n',
             f';\n;\t>>>   {MARK.upper()} OF POWER   <<<\n;\n'
             '_RLP42900\n'
             '\tmove\tr0,#<TomeCount\t\t; Tome Counter\n'
             '\tldw\t(r0)\n'
             '\tdec\tr0\n'
             '\tbmi\t_RLP42990\t\t\t; Not active\n'
             '\tinc\tr0\n'
             '\tsub\tr2\n'
             '\tbpl\t_RLP42950\t\t\t; Timer Not Expired\n'
             '\tnop\n'
             '\tsub\tr0\n'
             '_RLP42950\n'
             '\tsbk\t\t\t\t\t; Save Updated Counter\n'
             '_RLP42990\n', '_RLP42900')
    out.append(s)

    # ---- double fire rate: weapon state timers advance 2x ----------------------------------------
    s = ca.Src(fx, 'rlweapons2.a')
    s.after('_RLDoWeaponState\n\tmove\tr1,(<(FPSCount+RLGSUSNESXVarsO)) ; Subtract FPS Counter\n',
            f'\tmove\tr0,#<TomeCount\t\t; {MARK}: twice as fast\n'
            '\tldw\t(r0)\n'
            '\tdec\tr0\n'
            '\tbmi\t_RLDWS1000\n'
            '\tnop\n'
            '\twith\tr1\n'
            '\tadd\tr1\n'
            '_RLDWS1000\n', '_RLDWS1000')
    # The engine changes weapon state at most once per game frame and drops the time left over, so at
    # SNES frame rates (5-7 VBlanks a frame) a faster timer alone barely helps. With the Tome, keep the
    # leftover time (debt) and step straight on to the next state, so a fire cycle really takes half as long.
    s.sub('\tbpl\t_RLDWS3400\t\t\t; Underflow?\n\tnop\n;\twith\tr0\t\t\t\t; Yes!\n\tsub\tr0\n'
          '_RLDWS3400\n\tsbk\t\t\t\t\t; Save New Counter\n',
          '\tbpl\t_RLDWS3400\t\t\t; Underflow?\n\tnop\n'
          f'\tmove\tr1,r0\t\t\t\t; {MARK}: R1 = time debt\n'
          '\tmove\tr0,#<TomeCount\n'
          '\tldw\t(r0)\n'
          '\tdec\tr0\n'
          '\tbmi\t_RLDWS3300\t\t\t; No Tome: drop it\n'
          '\tnop\n'
          '\tmove\t(<WeaponStateCount),r1\t\t; Keep the debt\n'
          '\tiwt\tr15,#<_RLDWS2100\t\t; and go on to the next state now\n'
          '\tnop\n'
          '_RLDWS3300\n'
          '\tsub\tr0\t\t\t\t; Counter = 0\n'
          '\tmove\t(<WeaponStateCount),r0\n'
          '\tbra\t_RLDWS3500\n'
          '\tnop\n'
          '_RLDWS3400\n\tsbk\t\t\t\t\t; Save New Counter\n'
          '_RLDWS3500\n')
    out.append(s)

    # ---- double damage: multiplier (high byte of R4) x2 for every weapon hit ---------------------
    s = ca.Src(fx, 'rlweapons3.a')
    s.after('\n_RLFG7000\n',
            f'\tmove\tr0,#<TomeCount\t\t; {MARK}: double the damage multiplier\n'
            '\tldw\t(r0)\n'
            '\tdec\tr0\n'
            '\tbmi\t_RLFG7010\n'
            '\tnop\n'
            '\tfrom\tr4\n'
            '\tto\tr0\n'
            '\thib\n'
            '\tswap\n'
            '\twith\tr4\n'
            '\tadd\tr0\n'
            '_RLFG7010\n', '_RLFG7010')
    out.append(s)

    # ---- Tome pickup: inventory instead of Berserk -----------------------------------------------
    s = ca.Src(fx, 'rlmove7.a')
    s.sub('\tdc.w\t<(_IBerserk)\t\t\t; Berserk\n', '\tdc.w\t<(_IInvTome)\t\t\t; Berserk = Tome of Power\n')
    out.append(s)

    now = time.time()
    for s in out:
        s.save()
        os.utime(s.path, (now, now))       # smake rebuilds by date
        print('patched', s.name)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--fx', default=os.path.join(ca.ROOT, 'heretic-fx'))
    patch(os.path.abspath(ap.parse_args().fx))
