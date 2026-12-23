"""Heretic sound effects -> DOOM-FX (Sculptured SPC700 driver), replacing Doom's effect waves.

How Doom-FX plays an effect (notes/BMUS_FORMAT.md, rlsound.a, musicdrv.a):
  * effect e -> BFX record in module 0 ($2080 table): count, then 8-byte structs
    (BSN, volume, duration.w in driver ticks, note.w, priority, channel scan).
  * the BSN (6 bytes, $2156 table) names the wave; with tune word T in the 3-byte wave header the
    wave plays at  rate = 3960 Hz * 2^((note + T) / 240)  (calibrated against DOOM.WAD originals).
  * waves 1-9 are resident in module 0 (fixed APU space: replaced in place, never larger).
  * waves 10-36 are "turbo": 3-byte header + BRR streamed from ROM into one of 4 slots of the
    blast buffer ($B807, 3321 bytes each). MUSIC_O (107 x [bwave.b, ROM addr.l, bytes.w]) holds
    where each effect's blob is; the blobs are the (uncompressed) chunks of modules 21-47.
  * itemup (effects 5-7) was a synthesized chime (BSN 2, tone envelope). It becomes a turbo sample
    on wave 3 (unused by anything else) so pickups play Heretic's ITEMUP.

Every blob is rebuilt from the pristine Doom data, so the tool is repeatable. MUSIC_O is rewritten
from the final chunk addresses (the earlier music install left it pointing at stale offsets).

usage: py -I tools/heretic/heretic_sfx.py HERETIC/HERETIC1.WAD --install heretic-fx
then:  xc MUSIC_O -> MUSIC_O.C on the Amiga, touch musicdrv.a MUSICDAT.A rlsound.a, smake rl
"""
import argparse
import math
import os
import shutil
import struct
import sys
from fractions import Fraction

import numpy as np
from scipy.signal import resample_poly

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import snes_music as sm  # noqa: E402
import heretic_mus_to_snes as hm  # noqa: E402

FORK_MUSIC = 'DOOM-FX-master/DOOM-FX-master_community_fork/HD2/REALITY2/DATA/MUSIC'
BASE_HZ = 3960.0            # rate of a tune-0 wave played at note 0
TURBO_MAX = 3321            # bytes per blast slot ((13303 / 4) // 9 * 9), header included
BLAST = 0xB807
MIN_HZ = 4400               # below this, trim (with a fade) instead of lowering the rate further
SRC_HZ = 11025
TICKS_PER_S = 60
ITEMUP_EFFECTS = (5, 6, 7)
ITEMUP_WAVE = 3
# effects that become new streamed samples: (effects, unused wave number, lump). Their BSN is re-pointed
# at the wave; the blob is an orphan chunk that MUSIC_O points at (streamed, never uploaded).
STREAMED = [(ITEMUP_EFFECTS, ITEMUP_WAVE, 'ITEMUP')]

# Doom wave -> Heretic lump. Monster slots follow heretic_convert.py's pairing
# (Gargoyle=LostSoul, Fire Gargoyle=Cacodemon, Golem=Demon, Nitrogolem=Imp, Undead Warrior=Sergeant,
#  Disciple=Zombieman, Iron Lich=Baron). Heretic monsters use their sight sound as "active" sound.
WAVES = {
    1: 'PLROOF',    # noway / skldth
    2: 'SWITCH',    # swtchn / swtchx
    5: 'PLRPAI',    # plpain
    6: 'DOROPN',    # dooropen
    7: 'DORCLS',    # doorclos
    8: 'STFHIT',    # punch -> staff
    9: 'GNTUSE',    # sawidl / sawful -> gauntlets
    10: 'GLDHIT',   # pistol -> elven wand
    11: 'MUMSIT',   # bgact (Imp active -> Nitrogolem)
    12: 'MUMDTH',   # bgdth1
    13: 'HEDDTH',   # brsdth (Baron -> Iron Lich)
    14: 'HEDSIT',   # brssit
    15: 'MUMSIT',   # bgsit1
    16: 'IMPDTH',   # cacdth (Cacodemon -> Fire Gargoyle)
    17: 'IMPSIT',   # cacsit
    18: 'HEDACT',   # cybsit (not in E1)
    19: 'MUMAT1',   # claw (Imp melee -> Nitrogolem)
    20: 'IMPSIT',   # dmact (Demon/Caco/LostSoul active)
    21: 'IMPPAI',   # dmpain
    22: 'IMPAT2',   # firsht (fireball launch)
    23: 'PHOHIT',   # firxpl (fireball / rocket explosion)
    24: 'PLRDTH',   # pldeth
    25: 'KGTDTH',   # podth3 (Sergeant/Zombieman -> Undead Warrior/Disciple)
    26: 'KGTPAI',   # popain
    27: 'KGTSIT',   # posit1
    28: 'PSTART',   # pstart
    29: 'PSTOP',    # pstop
    30: 'MUMDTH',   # sgtdth (Demon -> Golem)
    31: 'MUMSIT',   # sgtsit
    32: 'BOWSHT',   # shotgn -> ethereal crossbow
    33: 'IMPAT1',   # sklatk (LostSoul charge -> Gargoyle)
    34: 'WIZSIT',   # spisit (not in E1)
    35: 'STNMOV',   # stnmov
    36: 'TELEPT',   # telept
}


def read_wad(path):
    d = open(path, 'rb').read()
    n, off = struct.unpack_from('<II', d, 4)
    out = {}
    for i in range(n):
        o, s, nm = struct.unpack_from('<II8s', d, off + 16 * i)
        out[nm.rstrip(b'\0').decode('latin-1')] = d[o:o + s]
    return out


def dmx(lump):
    fmt, rate, cnt = struct.unpack_from('<HHI', lump, 0)
    assert fmt == 3, 'not a DMX sound'
    pcm = (np.frombuffer(lump[8 + 16:8 + cnt - 16], np.uint8).astype(float) - 128.0) * 256.0
    return rate, pcm


def trim_silence(pcm):
    thr = np.abs(pcm).max() * 0.01
    nz = np.nonzero(np.abs(pcm) > thr)[0]
    return pcm[:nz[-1] + 1] if len(nz) else pcm


def fit_sound(pcm, src_hz, max_blocks, ref_rms):
    """-> (brr bytes, rate Hz, seconds). Lowers the rate to fit; below MIN_HZ trims with a fade."""
    pcm = trim_silence(pcm)
    dur = len(pcm) / src_hz
    budget = max_blocks * 16
    rate = min(src_hz, budget / dur)
    if rate < MIN_HZ:
        rate = MIN_HZ
    fr = Fraction(rate / src_hz).limit_denominator(200)
    out = resample_poly(pcm, fr.numerator, fr.denominator) if fr != 1 else pcm.copy()
    rate = src_hz * fr.numerator / fr.denominator
    if len(out) > budget:                               # trim, fading the last 25 %
        out = out[:budget]
        f = len(out) // 4
        out[-f:] *= np.linspace(1, 0, f)
    rms = math.sqrt(np.mean(out ** 2)) or 1.0
    out *= ref_rms / rms
    peak = np.abs(out).max()
    if peak > 30000:
        out *= 30000 / peak
    out = np.concatenate([out, np.zeros((-len(out)) % 16)])
    brr = sm.brr_encode([int(round(v)) for v in out])
    assert len(brr) // 9 <= max_blocks
    return brr, rate, len(out) / rate


def wave_rms(raw):
    s = np.array(sm.brr_decode(raw), float)
    s = trim_silence(s)
    return math.sqrt(np.mean(s ** 2))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('wad')
    ap.add_argument('--doom-music', default=FORK_MUSIC, help='pristine Doom-FX MUSIC_* (effect originals)')
    ap.add_argument('--install', help='DOOM-FX tree: its installed MUSIC_* are the base (Heretic songs)')
    ap.add_argument('--out', default='build/heretic/sfx')
    a = ap.parse_args()
    wad = read_wad(a.wad)
    doom = sm.Blob.load(a.doom_music)
    music_dir = os.path.join(a.install, 'HD2', 'REALITY2', 'DATA', 'MUSIC') if a.install else a.doom_music
    base = sm.Blob.load(music_dir)
    doom_o = open(os.path.join(a.doom_music, 'MUSIC_O'), 'rb').read()

    ram, mask = doom.apu_image(0)
    ram0 = bytes(ram)
    bfx_t = sm.w16(ram, sm.ARRAYBASE + sm.ARRAYS['bfx'])
    bsn_t = sm.w16(ram, sm.ARRAYBASE + sm.ARRAYS['bsn'])

    # effects per wave (BFX -> BSN -> tone)
    recs = {}                                   # effect -> [(struct addr, bsn)]
    users = {}
    for e in range(len(doom_o) // 6):
        p = sm.w16(ram, bfx_t + 2 * e)
        recs[e] = []
        for k in range(ram[p]):
            s = p + 1 + 8 * k
            b = ram[s]
            q = sm.w16(ram, bsn_t + 2 * b)
            recs[e].append((s, b))
            if not ram[q] & 2:
                users.setdefault(ram[q + 2], []).append(e)

    # Doom originals: resident (module 0) and turbo (modules 21-47) blobs
    turbo_mod = {}                              # bwave w lives in module w + 11 (21..47)
    for e in range(len(doom_o) // 6):
        bw, lo, hi, bank, nb = struct.unpack_from('<BBBBH', doom_o, 6 * e)
        if not bw or bw in turbo_mod:
            continue
        m = bw + 11
        g = doom.groups(m)
        assert len(g) == 1 and g[0][0] == BLAST and len(g[0][1]) == 1, m
        blob = doom.chunk(g[0][1][0])
        off = (lo | hi << 8 | bank << 16) - sm.ROM_BASE
        assert doom.C[off:off + nb] == blob, (bw, m)
        turbo_mod[bw] = (m, blob)
    assert sorted(turbo_mod) == list(range(10, 37)), sorted(turbo_mod)

    def note_of(w):
        e = users[w][0]
        return struct.unpack_from('<h', ram, recs[e][0][0] + 4)[0]

    def set_bfx(w_effects, secs, note):
        ticks = min(0x7FFF, int(math.ceil(secs * TICKS_PER_S)) + 2)
        for e in w_effects:
            for s, _ in recs[e]:
                struct.pack_into('<Hh', ram, s + 2, ticks, note)

    rep = ['# Heretic sound effects -> SNES', '',
           '| wave | Doom effects | Heretic | kind | rate Hz | seconds | bytes (max) |', '|---|---|---|---|---|---|---|']
    names = {}
    try:
        import re
        t = open(os.path.join(os.path.dirname(a.doom_music), '..', '..', '..', 'HD3', 'REALITY', 'MUSIC',
                              'doommus.asm')).read()
        names = {int(v): n for n, v in re.findall(r'^(\w+)_eff\s*=\s*(\d+)', t, re.M)}
    except OSError:
        pass
    all_rms = []
    new_turbo = {}
    for w, lump in sorted(WAVES.items()):
        src_hz, pcm = dmx(wad[lump])
        note = note_of(w)
        if w < 10:                                          # resident, in place
            st = sm.w16(ram, sm.SOURCEDIR + 4 * w)
            e = st
            while not ram[e] & 1:
                e += 9
            old = bytes(ram[st:e + 9])
            ref = wave_rms(old)
            brr, rate, secs = fit_sound(pcm, src_hz, len(old) // 9, ref)
            tune = int(round(240 * math.log2(rate / BASE_HZ))) - note
            struct.pack_into('<hB', ram, st - 3, tune, 0x40)
            ram[st:st + len(brr)] = brr
            ram[st + len(brr):e + 9] = bytes(e + 9 - st - len(brr))
            struct.pack_into('<HH', ram, sm.SOURCEDIR + 4 * w, st, st)
            kind, size, cap = 'resident', len(brr) + 3, len(old) + 3
        else:
            m, old = turbo_mod[w]
            ref = wave_rms(old[3:])
            brr, rate, secs = fit_sound(pcm, src_hz, (TURBO_MAX - 3) // 9, ref)
            tune = int(round(240 * math.log2(rate / BASE_HZ))) - note
            new_turbo[w] = (m, struct.pack('<hB', tune, 0x40) + brr)
            kind, size, cap = 'turbo', len(brr) + 3, TURBO_MAX
        all_rms.append(ref)
        set_bfx(users[w], secs, note)
        rep.append('| %d | %s | %s | %s | %.0f | %.2f | %d (%d) |' % (
            w, ' '.join(names.get(e, str(e)) for e in users[w]), lump, kind, rate, secs, size, cap))

    # itemup: chime -> sampled ITEMUP on wave 3, streamed like the other turbo effects (plus any STREAMED extras)
    streamed = []                                           # (effects, wave, blob)
    level = float(np.median(all_rms if all_rms else [wave_rms(b[3:]) for _, b in turbo_mod.values()])) * 0.8
    for effs, wave, lump in STREAMED:
        src_hz, pcm = dmx(wad[lump])
        brr, rate, secs = fit_sound(pcm, src_hz, (TURBO_MAX - 3) // 9, level)
        b_new = recs[effs[0]][0][1]
        b_ref = recs[0][0][1]                               # noway's plain sample BSN as template
        q, qr = sm.w16(ram, bsn_t + 2 * b_new), sm.w16(ram, bsn_t + 2 * b_ref)
        ram[q:q + 6] = ram[qr:qr + 6]
        ram[q + 2] = wave
        note = struct.unpack_from('<h', ram, recs[effs[0]][0][0] + 4)[0]
        tune = int(round(240 * math.log2(rate / BASE_HZ))) - note
        blob = struct.pack('<hB', tune, 0x40) + brr
        for e in effs:
            for s, _ in recs[e]:
                ram[s + 1] = 0x7F                             # full volume like the other samples
        set_bfx(effs, secs, note)
        streamed.append((effs, wave, blob))
        rep.append('| %d | %s | %s | turbo (new streamed sample) | %.0f | %.2f | %d (%d) |' % (
            wave, ' '.join(names.get(e, str(e)) for e in effs), lump, rate, secs, len(blob), TURBO_MAX))

    # module 0: same groups, patched bytes
    changed = [i for i in range(0x10000) if ram[i] != ram0[i]]
    assert all(mask[i] for i in changed), 'patched bytes outside module 0 uploads'
    mod0 = [(dest, [bytes(ram[dest:dest + len(data)])]) for dest, data in doom.module_blocks(0)]

    item_chunk = []

    def turbo_alias(m, blob):
        def make(pk):
            return [(BLAST, [pk.add(blob, compress=False)])]
        return make

    # every turbo module is rebuilt (new sample, or Doom's original: a wave replaced by an earlier
    # install goes back to Doom's when it leaves WAVES)
    aliases = {m: turbo_alias(m, blob) for m, blob in (new_turbo.get(w, turbo_mod[w]) for w in turbo_mod)}
    m_first = min(aliases)
    inner = aliases[m_first]

    def first_with_item(pk):
        for _, _, blob in streamed:                             # orphan chunks: streamed, never uploaded
            item_chunk.append(pk.add(blob, compress=False))
        return inner(pk)
    aliases[m_first] = first_with_item

    # keep every other module as installed (Heretic songs); replace module 0 and the turbo modules
    files = hm.repack(base, {0: mod0}, aliases)
    nb = sm.Blob(files)

    def rom_of(ci, blob):
        addr, size = nb.chunks[ci]
        assert not size & 0x8000 and size == len(blob)
        assert nb.C[addr - sm.ROM_BASE:addr - sm.ROM_BASE + size] == blob
        return addr

    O = bytearray(doom_o)
    for e in range(len(O) // 6):
        bw = O[6 * e]
        if bw in new_turbo or bw in turbo_mod:          # unreplaced turbo waves move with the repack too
            m, blob = new_turbo[bw] if bw in new_turbo else turbo_mod[bw]
            ci = nb.groups(m)[0][1][0]
            addr = rom_of(ci, blob)
            struct.pack_into('<BBBBH', O, 6 * e, bw, addr & 255, (addr >> 8) & 255, addr >> 16, len(blob))
    for ci, (effs, wave, blob) in zip(item_chunk, streamed):
        addr = rom_of(ci, blob)
        for e in effs:
            struct.pack_into('<BBBBH', O, 6 * e, wave, addr & 255, (addr >> 8) & 255, addr >> 16, len(blob))
    files['MUSIC_O'] = bytes(O)

    # verify: songs untouched, module 0 image as patched, effect blobs where MUSIC_O says
    for m in range(1, len(base.index)):
        if m not in aliases:
            assert nb.module_blocks(m) == base.module_blocks(m), m
    r2, _ = nb.apu_image(0)
    assert bytes(r2) == bytes(ram)
    for e in range(len(O) // 6):
        bw, lo, hi, bank, n = struct.unpack_from('<BBBBH', O, 6 * e)
        if bw:
            assert n <= TURBO_MAX and len(nb.C) >= (lo | hi << 8 | bank << 16) - sm.ROM_BASE + n

    os.makedirs(a.out, exist_ok=True)
    for k, v in files.items():
        open(os.path.join(a.out, k), 'wb').write(v)
    rep += ['', 'MUSIC_C %d bytes (installed %d).' % (len(files['MUSIC_C']), len(base.C))]
    open(os.path.join(a.out, 'sfx_report.md'), 'w').write('\n'.join(rep) + '\n')
    print('\n'.join(rep))
    if a.install:
        for k, v in files.items():
            p = os.path.join(music_dir, k)
            if os.path.exists(p) and not os.path.exists(p + '.doom') and k == 'MUSIC_O':
                shutil.copy(p, p + '.doom')
            open(p, 'wb').write(v)
        print('installed into', music_dir, '- now: xc MUSIC_O -> MUSIC_O.C, touch musicdrv.a MUSICDAT.A rlsound.a')


if __name__ == '__main__':
    main()
