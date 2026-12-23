# Heretic SNES

A total conversion of **Heretic** (Raven Software, 1994), shareware Episode 1 *City of the Damned*, for the
**Super Nintendo with the Super FX 2 chip**. It runs on Randy Linden's *Reality Engine* from
[DOOM-FX](https://github.com/RandalLinden/DOOM-FX), the engine behind SNES Doom (1995).

The most up to date built .sfc file can be found under "Releases".

The renderer stays as Randy built it: 65816 + Super FX 2, forward-facing sprites, solid-colour floors and
ceilings. Everything Heretic is converted from `HERETIC1.WAD` by the Python build scripts in this repository.

## Features

- All of Episode 1, E1M1–E1M9. Maps too large for the engine are split into 2–3 parts at choke points;
  each part has its own exit and carries your keys and inventory over, with no score screen in between.
- Heretic textures, sprites, weapons (Staff, Gauntlets, Elven Wand, Ethereal Crossbow, Dragon Claw),
  monsters, palette and sky.
- PC-style status bar with inventory: Quartz Flask, Shadowsphere, Ring of Invincibility, Torch, and a
  simplified Tome of Power (40 seconds of double damage and double fire rate for every weapon).
  Inventory controls: hold Select, then L/R to choose an item and A to use it.
- Heretic music (all 12 shareware songs) and sound effects on the SNES sound driver.
- Heretic title, menus, fonts, intermission map with level names, and credits.
- Pause-menu **CHEATS**: God Mode, Full Health, All Weapons + ammo, Level Select.

Not possible on this engine: flying (Wings of Wrath), and the Morph Ovum.

## What is (and is not) in this repository

| Included | Not included |
|---|---|
| `tools/`: Python converters and build tools, Amiga job scripts, test scripts | Any WAD (`HERETIC1.WAD`, `DOOM.WAD`, …) |
| `heretic-fx/HD/source`: DOOM-FX engine source with the Heretic changes (GPLv3) | Built ROMs (`.sfc`) and converted Heretic art, music or level data |
| `heretic-fx/HD3/REALITY/make`: Amiga art make scripts | Amiga Kickstart/Workbench, WinUAE, SAS/C, emulators |
| `notes/`: format and engine notes | |

Heretic's art, music, sounds and maps are © id Software / Raven Software. You build the ROM yourself from
your own copy of the shareware `HERETIC1.WAD`.

## Building

DOOM-FX only builds on an emulated Amiga. Walls and sprites are packed on the PC by `tools/heretic/mkwall.py`,
a Python port of MKWALL with byte-identical output that takes seconds instead of about 2 hours of emulated
Amiga time. The steps below follow the working pipeline. A from-scratch build
on another PC has not been verified yet, so issues and pull requests are welcome.

### Requirements

- Windows 10/11, Python 3.11+ with `numpy` and `Pillow` (`py -m pip install numpy pillow`)
- Shareware `HERETIC1.WAD`, placed at `HERETIC/HERETIC1.WAD`
- The DOOM-FX community fork, unpacked at `DOOM-FX-master/DOOM-FX-master_community_fork`
  (used as the pristine reference) and copied to `heretic-fx/`; then copy this repository's
  `heretic-fx/` over it
- WinUAE with an Amiga 4000 setup (Kickstart and Workbench 3.1, SAS/C 6.50), as described in the DOOM-FX
  README. `tools/amiga/uae.py setup` writes the headless configuration; `py tools/amiga/uae.py -h` for options
- [Mesen 2](https://www.mesen.ca/) to play and test the ROM

### Order

Every script prints its options with `-h`. Amiga jobs run with
`py tools/amiga/uae.py run tools/amiga/jobs/<job>.job --tree heretic-fx --timeout 3000`.

1. **Art, palette, HUD, menus**: `py tools/heretic/heretic_art.py HERETIC/HERETIC1.WAD --fx heretic-fx --fork DOOM-FX-master/DOOM-FX-master_community_fork`,
   then `py tools/heretic/mkwall.py --fx heretic-fx both` and the job `heretic_tex.job` (MKTEX, ROM), then
   `py tools/heretic/heretic_skyfix.py --fx heretic-fx` and the job `heretic_hud.job`.
   The palette layout is fixed by `tools/heretic/palette_lock.json`. The jobs `heretic_art.job` and
   `heretic_art_images.job` do the same packing with the original Amiga MKWALL (about 2 h).
2. **Engine code**: `heretic_hudcode.py` and `heretic_gameplay.py` (`--fx heretic-fx --fork …`), then
   `heretic_tome.py --fx heretic-fx` (Tome of Power), `heretic_gauntlets.py --fx heretic-fx` (no
   Gauntlets idle sound) and `heretic_automap.py --fx heretic-fx` (automap colours, and room for more
   visible floors, which fixes a freeze in E1M6 part 2). Rerun these three whenever the first two are
   rerun. The job `heretic_automap.job` also converts the font of the automap and pickup messages.
3. **Music and sound**: `heretic_mus_to_snes.py HERETIC/HERETIC1.WAD --install heretic-fx`, then
   `heretic_sfx.py HERETIC/HERETIC1.WAD --install heretic-fx` (music first), then the job `heretic_sfx.job`.
4. **Levels**: `heretic_levels.py --wad HERETIC/HERETIC1.WAD --fx heretic-fx`, then `--patch-asm`,
   then the job `heretic_rip_levels.job`, then
   `heretic_stairs.py --wad build/heretic/HERETIC1_SLOTS.WAD --fx heretic-fx --maps E1M1,…,E2M7`.
   Split plans are made with `heretic_splitplan.py` / `heretic_splitbuild.py` (see `heretic_split.py`).
5. **Intermission and credits**: `heretic_intermission.py --wad … --fx heretic-fx --patch-asm`, the job
   `heretic_score_art.job`, and `heretic_credits.py`.
6. **Cheats menu**: `heretic_cheats.py --wad HERETIC/HERETIC1.WAD --fx heretic-fx --patch-asm`, then the job
   `heretic_cheats.job`. Run it after steps 1 and 4: `heretic_art.py` rewrites `rlmenus.a`.

The ROM is written to `heretic-fx/HD/compbi/RL5934.sfc`. After source-only changes, the job `relink.job`
rebuilds it in about 6 minutes.

## Credits

See [credits.txt](credits.txt). The Reality Engine and DOOM-FX are by Randy Linden (Sculptured Software);
Heretic is by Raven Software and id Software.

## License

The engine source and the tools in this repository are released under the
[GNU GPL v3](LICENSE), the license of DOOM-FX. Heretic's game data is not covered and is not included.
