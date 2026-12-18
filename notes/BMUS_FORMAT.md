# DOOM-FX SNES music: driver + blob format (Sculptured Software BMUS)

Source: `heretic-fx/HD3/REALITY/MUSIC/turbo.all` (MD700.ASM, Bill Williams, SPC700 side), 65816 loader
`HD/source/musicdrv.a`, unpacker `HD/source/comp.a` (UnPackRL). Tools: `tools/heretic/snes_music.py`
(reader / disassembler / RLC codec), `tools/heretic/mus.py`, `tools/heretic/heretic_mus_to_snes.py`.

## Main loop and dispatch (turbo.all)
| Line | What |
|---|---|
| ~1585 | idle loop: `COUNTER1_R` (Timer 1, 160 × 125 µs = 20 ms) → `SongTempo` accumulator → `ProcessMusic` |
| 4445 | `ProcessMusic`: walk the players (tracks) and jump through `PState_Vectors` (count / melody / pitch-bend states) |
| 4706 | `DoPlay_Melody` / `PlayMelody`: fetch byte; `>= $E0` → `Melody_Vectors[(b & $1F)]` |
| 5405 | `Melody_Vectors` ($E0–$FF), 5442 `ExtendedMelody_Vectors` ($EE xx) |
| 4771 | `PlayABSNote` / `PlayMidiNote` / `PlayDuration` |
| 4816 | `PlayANote`: per-note voice allocation (`FindAChannel`), using the track's allocation flags, start and mask |
| 5799 | DCOM table (65816 → APU commands; 6 = start song, 42 = master tempo) |

## Song and melody format
- **Song** (`SONGBASE`: pointer table at `$25C4`, resident in module 0): `count.b`, then `count` × melody pointer (LE, APU address). Each melody is one monophonic **track**; at most 20 (`MAXTRACKS`).
- **Melody byte stream:**

| Byte | Meaning |
|---|---|
| `$00–$7F` | relative note: pitch += `(b>>3)-8` (−8..+7 semitones), duration `(b&7)+1` ticks |
| `$80–$BF` | absolute note `b-96` (MIDI 32..95), then a duration byte |
| `$C0–$DF` | rest (releases the note) for `b-$BF` ticks (1..32) |
| `$E0` hwdetune.w | `$E1` ampart.b · `$E2` stereoart.b · `$E3` toneart.b · `$E4` pitchart.b |
| `$E5` flags start mask | channel allocation. Flags: 1 best-fit, 2 empty-only, 4 search forward, 8 standard, $10 muted, $20 lock priority, $40 rotate |
| `$E6` | standard allocation · `$E7` reset track · `$E9` mask = effects voice mask · `$EA` release |
| `$EB` / `$EC` | enter the pitch-bend sub-stream (`$EC` also releases): hi nibble = step−8 (1/20 semitone), lo nibble = ticks; `00` back to melody, `01 n` wait, `02` note off, `0x nn` long bend |
| `$ED` v | velocity (volume = EVol × vel / 256) |
| `$EE 00` n | set wave offset · `$EF` note dur: absolute MIDI note, any range |
| `$F0` | end (track stops) |
| `$F1` w | delta expression (volume × w/256) · `$F2` v: expression / EVol 0..127 · `$F3` p: priority |
| `$F4` | next note tied |
| `$F5` b | sound = BSN instrument id |
| `$F6` | call phrase: begin.w end.w loops.b(0=∞) freqofs.w volscale.w ninst.b inst[] |
| `$F7` w | detune (1/20 semitone, signed) |
| `$F8` `$FD` `$FE` `$FF` | wait 32 / 64 / 128 / 256 ticks; the note keeps sounding |
| `$F9` | loop: melody restarts from its first byte |
| `$FA` t | song tempo · `$FB` p: pan (signed) · `$FC` | no retrigger (slur) |

- **Timing:**
  - A tick is 20 ms when tempo `t = 0`.
  - Otherwise the music advances whenever `TempoCount + t` overflows 256, so the rate is 50·t/256 Hz.
  - Doom used 235 (45.9 Hz) or 0 (50 Hz).
- **Pitch:**
  - The trigger value is MIDI × 20 − 900, plus microtone, detune and transpose.
  - The waveform tuning word turns that into a DSP pitch.
- **Defaults on reset:** EVol 127, velocity $FF, priority 64, pan 0.

## Instruments
- **BSN sound** (6 bytes; table `$2156`): `modes amp tone pitch stereo echo`.
  - Mode flags: 1 amp envelope, 2 tone envelope (otherwise `tone` = wave number), 4 pitch envelope, 8 stereo envelope, $10 echo, $20 pitch modulation, $40 no note, $80 one-shot.
- **Wave:**
  - The DSP source directory at `$1F00` has 4 bytes per wave: start, loop.
  - The 3 bytes before the BRR data are the tuning word and a mode byte (bit 7 noise, $40 retrigger, $20 looped).
- **Envelope** (amp table `$221E`, pitch `$2292`, stereo `$22BA`): 8-byte header (susstart, susend, nexttime, ticks/slot, slew, table length, table word size, special), then the table.
- **IDs are global.**
  - 0–38 are the resident effect sounds.
  - 39–92 are the Doom music sounds, uploaded per song module.

### Usable bank (Doom SNES music sounds, from donor modules; labels inferred from midinfo.txt plus note ranges)
| BSN | Wave | Bytes | Doom usage | Label |
|---|---|---|---|---|
| 46 | 45 | 657 | note 36 | kick |
| 42 | 41 | 2475 | note 75 | snare |
| 47 / 49 / 50 / 41 | 40 | 1719 | 68 / 70 / 60–64 / 62–66 | closed hat / open hat / crash / ride (same noise wave, different envelopes) |
| 43 | 42 | 1647 | 57–78 | tom |
| 45 | 44 | 972 | 26–40 | synth bass (synbass2) |
| 44 | 43 | 3249 | 36–67 | rhythm guitar (odguitar) |
| 51 | 46 | 1647 | 45–83 | lead guitar (distortion) |
| 61 (52, 57, 73, 74, 87, 88) | 39 | 3861 | 35–91 | string pad (synstr2; also stood in for violin and choir) |
| 59 / 68 | 51 | 1647 | 55–84 | choir pad |
| 60 / 65 | 52 | 1476 | 47–71 | synth brass (trumpet) |
| 66 / 70 | 55 | 612 | 67–89 | marimba / music box |
| 67 | 56 | 1620 | 38–50 | timpani |
| 69 / 62 | 53 | 1368 | 31–55 | low strings |
| 72 / 78 | 58 | 2160 | 51–75 | tremolo violin |
| 79 | 60 | 45 | 60–77 | square lead (2-block loop) |
| 86 | 65 | 972 | 44–55 | pizzicato / pluck |
| 53, 55, 56, 63, 71, 75, 81–85, 89–92 | 47–49, 54, 57, 59, 61–64, 66–68 | — | — | single-song oddities (FX, woodblock, synth piano, noise); not mapped |

## Blob (ROM) format
- **`MUSIC_I`** (48 words): module → offset into `MUSIC_L`.
- **`MUSIC_L`**: groups of `[APU dest.w, chunk#.w …, $FFFF]`; dest `0` ends the module.
- **`MUSIC_T`**: 5 bytes per chunk, giving ROM address (3 bytes, from `$470000`) and size.w.
  - Bit 15 of the size means RLC-compressed: the stored chunk is `[unpacked size.w][stream]`.
- **`MUSIC_C`**: the chunk data (`MUSICDAT.A`, section at `$470000`).
  - Chunks are shared between modules, for example the same wave used by several songs.
- **Size limits:** a chunk unpacks to at most 16 KB (`_MDDeCompBuffer`), and the compressed stream must stay under 8 KB.
- **RLC:** backward LZ (`unpack_rl` / `pack_rl` in snes_music.py). It round-trips all 371 Doom chunks and is about 0.6 % smaller than the original packer.
- **Modules:**
  - 0 is resident: driver tables, effects, BSN 0–40.
  - 1 is a placeholder.
  - 2–20 are songs (song id = module<<8 | song#, see `EMSONGTable` in rllevels.a).
  - 21–47 are effect waves, each loaded on demand at `$B807`.

## APU memory map
| Range | Contents |
|---|---|
| `$0700–$1EDF` | driver code and variables |
| `$1EE0` | ARRAYBASE pointer table |
| `$1F00–` | source directory |
| `$2080–$25FF` | BFX, BSN and envelope tables, song table |
| `$2908–$6516` | module 0 (effect waves, BSN, envelopes) |
| **`$6517–$B48F`** | song module data |
| `$B490–$B74E` | module 0 resident effect melodies (do not overwrite) |
| `$B807–$C4D6` | on-demand effect wave slot (largest effect module) |
| **`$B807–$EBFF`** | turbo (streamed) SFX buffer: `doommus.asm` `BlastBufferAddress=$B807`, `TotalBlastBufferSize=13305`, 4 slots. **Not free**: songs that spilled here caused static on effects and garbage on pause |
| `$EC00–$FBFF` | echo buffer (EDL 2) |
| `$FC00–$FFBF` | driver tables and download code |

## Heretic converter (heretic_mus_to_snes.py)
- **Mapping:** MUS (140 Hz) is converted to note events. GM programs and drum keys map to the bank above (`GM_OVERRIDE`, `DRUMS`).
- **Polyphony cap:**
  - A compile-time 7-voice allocator thins notes. Steal order: weakest priority, then oldest. Kick and snare beat melody, which beats other percussion.
  - Survivors go into lanes: one monophonic track per MUS channel or per drum sound, at most 20.
- **Runtime allocation:** each track uses `E5 05 00 7F`, i.e. best-fit over voices 0–6.
  - Priorities: kick/snare 200, melodic 140, other drums 110.
  - Track 0 sets `E9 F8`, so effects may use voices 3–7. Voice 7 is never used by music.
- **Levels:**
  - Per-sound level = Doom's median EVol×vel/256 for that sound, scaled by MUS volume×expression.
  - Velocity is quantised (8 levels, with hysteresis).
  - Pan is scaled to ±32.
  - Pitch bend becomes a detune at note-on only (no in-note slides yet).
- **Layout and packing:**
  - Waves, the meta block (envelopes, BSN structs, song struct) and the melodies are first-fit into the two free regions.
  - Each module also writes source directory, BSN and envelope pointer entries, plus its song table entry.
- **Slots:**
  - TITL → intro (2/0), INTR → inter (3/1), E1M1–9 → modules 4–12, CPTD → 13.
  - Modules 14–20 (Doom E2/E3) alias the E1M1–E1M7 data and write their own song pointer.
- **Repack:** modules 0, 1 and 21–47 are copied unchanged (re-packed). The output is verified by rebuilding every module image and checking:
  - melody bytes;
  - final `F9` loop;
  - identical tick totals per track;
  - resident `$B490–$B74E` intact.
- **Results:** see `build/heretic/music/music_report.md`. `MUSIC_C` is 140 KB against Doom's 165 KB.
