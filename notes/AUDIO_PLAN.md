# Heretic audio -> DOOM-FX: plan (2026-12-15)

## What the engine has
- **Driver**: Sculptured Software's SPC700 driver, BMUS format. Source: `HD3/REALITY/MUSIC/turbo.all`
  (MD700.ASM, Bill Williams); command set: `dcom.i`.
- **Data**: one prebuilt blob, `RLDATA:MUSIC/MUSIC_C` (165 KB at ROM $470000, `MUSICDAT.A`).
  Randy's SPMUS 1.2 packed it from 41 modules: module 0 = effects, then one module per song.
  `mustext` lists every block (ROM load address, APU address, size).
- **Equates**: `doommus.asm` has 107 effect slots (`<name>_eff`, `_BWV` sample wave, `_BWV_SZ`
  bytes) and the song modules (`e1m1_sng_MODULE` ...). Levels pick songs via `EMSONGTable` (`rllevels.a`).
- **Missing**: the MIDI -> BMUS compiler and the sample sources (`HD2/REALITY2/SOUNDS` is empty).
  `midinfo.txt` / `PatchList` show how Sculptured mapped each Doom MIDI channel to ~20 SNES patches.
- **Streamed effects**: "turbo"/blast effects are streamed from ROM (`rlsound2.a`/`rlsound3.a`,
  MaxRLTSounds 4). They are not limited by APU RAM.

## Heretic source material (HERETIC1.WAD)
- ~80 DMX sound lumps, 8-bit, 11025 Hz, ~950 KB raw.
- 12 MUS songs: MUS_E1M1-E1M9, MUS_TITL, MUS_INTR, MUS_CPTD.

## Phase A: sound effects (do first; no driver changes)
1. `tools/heretic/heretic_sound.py`: parse MUSIC_C using the `mustext` block map. Find each BWave
   (sample) block of module 0, and decode/encode SNES BRR (9-byte blocks, 16 samples).
2. Map the 107 Doom effect slots to Heretic sounds. For example:
   - player: plpain -> PLRPAI
   - doors: doropn -> DOROPN
   - pickups: itemup -> ITEMUP, wpnup -> WPNUP
   - switches: swtchn -> SWITCH
   - weapons: pistol -> GLDHIT/wand, shotgn -> BOWSHT, saw* -> GNT*
   - monsters, matching the IMAGE_MAP pairs: posit/podth -> WIZSIT/WIZDTH, etc.

   Unused Heretic sounds are dropped.
3. Resample each sound so its BRR fits the slot's existing `_BWV_SZ`. In-place replacement keeps
   every APU address and loop offset valid. Sounds that would be too short at a usable rate move to
   turbo (streamed) slots, or get a re-laid-out module 0 (needs our own SPMUS-style packer).
4. Verify in Mesen: trigger each sound in E1M1 and listen. Mesen's APU debugger shows sample addresses.

## Phase B: music
- **B0, interim, free**: keep Doom-FX's songs and map E1M1-E1M9 + title + intermission in
  `EMSONGTable` to the closest-mood Doom-FX modules.
- **B1, real Heretic music**: write a MIDI -> BMUS compiler (`tools/heretic/heretic_music.py`):
  1. Reverse the BMUS track format from `turbo.all`: note/rest/instrument/volume/pan commands,
     tempo and loop.
  2. Convert MUS -> MIDI events. Assign each Heretic channel's GM program to the nearest existing
     patch (the `midinfo.txt` approach); drums use the existing drum kit.
  3. Emit one module per song, sharing patches. Repack MUSIC_C with a Python packer that writes the
     same chunk/block layout as SPMUS, and regenerate the `doommus.asm` equates.
  4. Limits: 8 voices total (the effects borrow voices), and APU RAM (64 KB) shared by driver,
     samples, song and effect buffers. Heretic songs use up to ~10 channels, so some channels
     merge or drop.
- **Risk**: the BMUS format must be reverse-engineered from the driver. Try B1 on MUS_E1M1 first,
  before committing to all 12.
- **Status (2026-12-15)**: B1 is built and all 12 songs convert. The format is documented in `notes/BMUS_FORMAT.md`.
  - Run: `py -I tools\heretic\heretic_mus_to_snes.py HERETIC\HERETIC1.WAD --out build\heretic\music`.
  - Then add `--install heretic-fx`, which writes `HD2/REALITY2/DATA/MUSIC/MUSIC_[ILTC]` and keeps a `.doom` backup.
  - Then relink with `smake rl`.
  - The `doommus.asm` equates are unchanged: songs keep their module and song ids.
  - Not yet heard in Mesen.
  - Open items:
    - in-note pitch bends;
    - CallPhrase compression;
    - Heretic E2/E3 songs from the full WAD for slots 14–20.

## ROM budget
MUSIC_C is 165 KB today. Heretic songs are similar in length, and the patches are reused, so the
target is the same size. ROM free space is to be measured after the current build (title, menus
and audio all compete for it).
