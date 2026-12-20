# DOOM-FX engine facts relevant to the Heretic conversion

Sources: `DOOM-FX-master/source` (Randy Linden's original) and the community fork
(`heretic-fx/` is our working copy of the fork).

## Build pipeline (verified 2026-12-14)
- Everything Amiga-side runs headless: `py tools/amiga/uae.py run <job> [--tree heretic-fx]`.
  Fresh boot assembles every `.a` (objects live in `RAM:RLOBJ`), ~6 min per ROM.
- Vanilla fork build `RL5934.sfc` == retail `Doom (USA).sfc` except 2,086 bytes (0.10%, header
  checksum + small runs); boots identically through legal/logo/title/E1M1 in Mesen.
- Level pipeline: `DOOMDATA:LEVELS/ExMy/<raw Doom lumps>` -> `RIPDOOM -L... -ORLLEV:ExMy -H`
  (run from `RL:binaries`, which holds `TEXTURELIST` / `FLOORLIST`) -> `RLLEV:ExMy/*` -> `image`d by `exmy.i`.
- `rage.i` `useExMy` / `useE1M1ONLY` select which levels go in the ROM.

## Runtime limits (`rle.i`, tables in 64 KB Super FX RAM)
| Item | Max | Note |
|---|---|---|
| Sectors | 205 | RIPDOOM checks the same |
| Lines | 1118 | |
| Vertexes | 1056 | |
| Fixed objects | 180 | per loaded skill; RIPDOOM only errors at 250 |
| Movable objects | 100 | monsters **and** projectiles; RIPDOOM only errors at 180 |
| Visible: segs 168, floors 40, sectors 63, objects 28 | | renderer per-frame |

## Line types the engine executes
- Use (`rluse2.a _RLUseCode`): 1 7 9 11 14 18 20 21 23 26 27 28 29 31 32 33 34 42 51 61 62 63 70 102 103
- Walk (`rlmove7.a _RLTriggerCode`): 2 3 5 8 10 13 16 19 22 30 35 36 37 38 39 52 56 58 59 73 74 75 77 82 86 87 88 89 90 91 97 98
- RIPDOOM's `WADLINETYPEFLAGS` only covers 0-109 and stores the type in one byte.
- **Heretic 105 (W1 secret exit) has no engine equivalent.** Needs: `_GExitSecret` in `_RLTriggerCode`
  (table extended to 105) + RIPDOOM flag byte 105 = `$04` (binary patch of the table, or rebuild RIPDOOM).
- Secret-exit routing is Doom's: `rage.a NextLevelI` = E1M3->E1M9->E1M4. Heretic needs E1M6->E1M9->E1M7.

## Things
- RIPDOOM keeps only Doom types in `WADtoRLOBJECTNUMS` (`ripdoom3.asm`); others are silently dropped.
- E1M8 special: `rlmobjects2.a _RLMABaronOfHellDie` fires tag 666 when the Barons die -> Iron Lich uses the Baron slot.
- Each RL object type = one sprite set; several Doom types share slots (e.g. all pillars -> 76).

## Art pipeline (tools/heretic/heretic_art.py)
- **Palette**: 256 SNES CGRAM slots shared by the 8bpp 3D view *and* the HUD (4bpp blocks: faces/menu
  skulls 8, arms/weapons 9, plasma flash 11, numbers/keys 14, status bar/fonts 15/3/2/0, PAUSE/RLFONT
  direct). Doom's layout (`RLART:BaseRGBReMap` CMAP) is a permutation of PLAYPAL. Engine images
  `RLDATA:COLOUR/BASERGB.RGB` (14 x 256 BGR555 LE, RIPDOOM gamma -a + round -u) and `COLOURMAPS`
  (34 x 256, slot 0 -> 0). We write both directly; Heretic colours are assigned 1:1 to slots by
  linear_sum_assignment, weighted to keep HUD slots near their Doom colour.
- **Walls**: MKWALL reads `WallList` (cwd = HD:source) -> one IFF per wall, pixel = slot, 0 = empty;
  width power of 2 (stored as modulo), height <= 255; IFF bounding box = last non-zero col/row.
  Columns deduplicated. MKTEX (`-1`, cwd needs TextureList + WallList) -> TEXTURE.TBL/DAT.
  TextureList entry = 4 lines: `NAME,w,h[,SWITCHPARTNER]` / ` WALL,0,0` or alias / wall# or blank / blank.
- **Images**: MKWALL `-i -c` reads `ImageList` (name / IFF path). Slot numbers fixed by `rlimages.i`
  (232 slots, front views only). Shipped ImageList lacks the 3 barrel-explosion entries after BAR1B0.
  Offsets are ignored: images are bottom-anchored on the floor, so a tall transparent pad + 1 dark
  anchor pixel lifts wall torches. Strips: bottom-up, `$00,$00-$7F` skip / `$00,$80-$FF,c` repeat.
- **Banks**: MKWALL may use ROM banks $01-$0D and $18-$3F; writes `RL:rlwallimgdef0-3.a` (copy to HD:source).
- **Python MKWALL** (`tools/heretic/mkwall.py`): byte-identical port (checked on every output file), seconds
  instead of ~2 h. Strip search order: a full copy anywhere (banks 63..0, offsets high..low), else the
  longest bank-tail/strip-head overlap (ties: higher bank), else append to the first bank with room.
  Walls #0/#1 (skies) are stored raw; still run `heretic_skyfix.py` afterwards.
- **Middle textures** on two-sided lines are drawn solid: the converter strips see-through ones.

## HUD + player weapons (tools/heretic/heretic_hud.py, called by heretic_art.py)
- HUD IFFs keep Doom-FX geometry; pixels are local 0-15 of one CGRAM block. xg deletes its .rgb, so
  IFF CMAPs are ignored: colours come only from BASERGB. xg `-sW,H` = size in 8x8 tiles (Status 27x4,
  StatNum 20x2, StatArms 32x2, StatFaces 24x16, keys 2x1 each). `-cN` meaning unknown; left as is.
- Blocks now hold Heretic colours (weighted k-medoids, 15 each): 0 status bar, 8 life gem (was faces),
  9 staff + ARMS, 10 wand, 11 crossbow, 12 claw, 13 gauntlets, 14 FONTB digits (gold) + key gems.
  Remaining Heretic colours fill the other slots; ~26 rare ones merge into neighbours. A palette
  change means walls + images must be repacked (`mkwall.py`, seconds; Amiga MKWALL ~2 h).
- **Title** (`title.a`): Mode 1 BG1 4bpp, 8 sub-palettes (pixel = pal*16+i, xg keeps Title.rgb ->
  own CGRAM), 256x224 used of the 320x224 IFF, defs at VRAM $0000/$2000 (<= 1024 tiles).
  Heretic TITLE 320x200 -> 256x224 is aspect-correct. TextFont on the title uses palette 3 idx 7/11.
- **Menus** (`rlmenus.a`, tools/heretic/heretic_menus.py): text IFFs use global pixels 32-47
  (CGRAM block 2, now FONTB green). Cursor entry `(y<<8)+x`: y = line top + 54, x = text x + 2.
  The Music/Sounds toggle copies the 16x16 cell at tile rows 9-10, cols 0-1 (state 0, "FF") or
  2-3 (state 1, "N"), to `((row*32)+col)`. The tool re-patches cols and cursor x from the fork's copy.
- **Fonts**: TextFont and rlfont are 8x8 ASCII grids (char c at 8*(c%16), 8*(c//16)). TextFont:
  59 = face, 55 = shadow. rlfont: direct 8bpp slots. Both are now FONTA (silver).
- **Palette lock**: `tools/heretic/palette_lock.json` (slot -> Heretic index, block colours) freezes
  the layout. With it, HUD/weapon art edits only need Cutter + xg + `smake rl` (~10 min).
  `--repalette` re-plans it and overwrites the lock; then walls + images must be re-imaged.
- Weapons: CUT LBMs are 320x256 canvases, gun bottom at y=200, centre x~134. Doom-FX shows the whole
  Doom psprite at ~0.65 scale. Heretic frames: screen x1 = 1-leftoffset, y1 = 32-topoffset; cut at the
  ready frame's bottom (max row 195, fullscreen framing) and mapped to canvas row 200.
  Each CutList's `# palette N` = OBJ palette N = CGRAM block 8+N (flash overlays reuse it).
  Doom slots: Fist=staff, Pistol=wand, ShotGun=crossbow, ChainGun=dragon claw, ChainSaw=gauntlets.
  Flash overlays = full Heretic fire frames. Cutter: run `RL:CUTTER/Cutter RL:CUT/CutList<weapon>`
  directly (cwd RL:, `stack 20000`), first after boot: via `Execute make/CUT/Cut` after the xg steps
  it hung for 30+ min on ShotGun; called directly, all five weapons cut in ~35 s.

## Textures / flats
- `TEXTURELIST`: `NAME,w,h` then patch lines (` PATCH,x,y`) + wall number, or an alias line naming
  another texture. Unknown names silently become wall #1. Only 63 real walls exist in the SNES ROM.
- `FLOORLIST`: name / IFF path / palette index - floors and ceilings are solid colours.
- Until the Heretic art pipeline exists, `heretic_convert.py --proxy-art` renames Heretic textures/flats
  to the nearest-colour Doom ones present in the ROM.
