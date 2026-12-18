"""Heretic SNES: CHEATS menu on the pause screen (always visible).

  Pause menu   RESTART LEVEL / NEW GAME / MUSIC / SOUNDS / CHEATS
  CHEATS       GOD MODE: ON/OFF (toggle, kept with the saved settings), FULL HEALTH, WEAPONS+AMMO,
               LEVEL SELECT (16 slots, two columns; Left/Right switch column; starts the level as
               a new game at the current skill)

  Art (no MKWALL): MainMenu (14 rows, toggle cells moved to rows 12-13), CheatMenu, LevelMenu.
  Code: rlmenus.a (menus + cheat routines), rlram1.a/vars.a (_CheatGod saved setting),
  rlram7.a (CheatGod GSU copy), rlplayer.a (copy at level start), rlplayer2.a (_RLDamagePlayer).

  Run after heretic_art.py and heretic_levels.py --patch-asm (heretic_art rewrites rlmenus.a):
    py tools/heretic/heretic_cheats.py --wad HERETIC/HERETIC1.WAD --fx heretic-fx [--patch-asm] [--preview f.png]
  then tools/amiga/jobs/heretic_cheats.job (menu art + relink). Idempotent.
"""
import argparse
import json
import os
import re
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import heretic_menus as hm          # noqa: E402
from heretic_art import Wad         # noqa: E402
from heretic_levels import LEVELS   # noqa: E402

ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
FORK = os.path.join(ROOT, 'DOOM-FX-master', 'DOOM-FX-master_community_fork')
TAG = 'HERETIC CHEATS'


def level_names():
    out = []
    for _map, _part, name in LEVELS:
        n = name.upper()
        n = n[4:] if n.startswith('THE ') else n
        out.append(n.replace(' PT.', ' '))
    return out


# ----------------------------------------------------------------------------- art
def build_art(wad, fx, lock, preview=None):
    hw = Wad(wad)
    hpal = [tuple(hw.by['PLAYPAL'][i * 3:i * 3 + 3]) for i in range(256)]
    slot_h = json.load(open(lock))['slot_h']
    block2 = [slot_h[32 + i] for i in range(16)]
    fart = os.path.join(FORK, 'HD2', 'REALITY2', 'ART')
    art = os.path.join(fx, 'HD2', 'REALITY2', 'ART')
    patch = hm.menus(hw, hpal, fart, art, block2)
    lv, ntiles, pos = hm.level_menu(hw, hpal, fart, art, block2, level_names())
    print('LevelMenu tiles', ntiles, '(max 256)')
    assert ntiles <= 250, 'LevelMenu: too many tiles for MenuDeCompBuffer'
    patch['level_pos'] = pos
    if preview:
        from heretic_hud import read_iff_rgb
        ims = []
        for n in ('MainMenu', 'CheatMenu'):
            im, idx, _ = read_iff_rgb(os.path.join(art, n))
            rgb = np.array([im.cmap[v] for v in idx.reshape(-1)], np.uint8).reshape(idx.shape + (3,))
            ims.append(rgb[:112, :256])
        ims.append(lv[:112, :256])
        sheet = np.zeros((112 * 3 + 8, 256, 3), np.uint8) + 40
        for i, a in enumerate(ims):
            sheet[i * 116:i * 116 + a.shape[0], :a.shape[1]] = a
        Image.fromarray(sheet).resize((512, sheet.shape[0] * 2), Image.NEAREST).save(preview)
    return patch


def make_scripts(fx):
    d = os.path.join(fx, 'HD3', 'REALITY', 'make', 'art')
    for name, rows in (('MainMenu', 14), ('CheatMenu', 14), ('LevelMenu', 14)):
        txt = (f'xg -pRLART:{name} -dRLDATA:ART/{name} -ms -q1 -s32,{rows} -c15\n'
               f'delete RLDATA:ART/{name}.rgb\n'
               f'xc -iRLDATA:ART/{name}.map0 -oRLDATA:COMP/{name}.map0\n'
               f'xc -iRLDATA:ART/{name}.def0 -oRLDATA:COMP/{name}.def0\n'
               'touch rlmenus.a\n')
        open(os.path.join(d, name), 'wb').write(txt.encode('latin-1'))
    job = os.path.join(ROOT, 'tools', 'amiga', 'jobs', 'heretic_cheats.job')
    open(job, 'w', newline='\n').write(
        '; Heretic cheats menu: menu art -> xg, then relink (palette locked: no MKWALL)\n'
        'CD HD:source\nExecute setuprl\nCD HD:source\n'
        'Execute RL:make/art/MainMenu\nExecute RL:make/art/CheatMenu\nExecute RL:make/art/LevelMenu\n'
        'Echo "@@CHEAT-ART-DONE"\nCD HD:source\nsmake rl\nList HD:compbi\n')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--wad', required=True)
    ap.add_argument('--fx', required=True)
    ap.add_argument('--lock', default=os.path.join(HERE, 'palette_lock.json'))
    ap.add_argument('--preview')
    ap.add_argument('--patch-asm', action='store_true')
    a = ap.parse_args()
    p = build_art(a.wad, a.fx, a.lock, a.preview)
    print('toggle columns', p['toggle'], 'shift', p['shift'])
    make_scripts(a.fx)
    if a.patch_asm:
        import heretic_cheats_asm
        heretic_cheats_asm.patch(a.fx, p, level_names())
