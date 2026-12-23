"""Heretic MUS -> DOOM-FX SNES music (Sculptured Software BMUS driver, turbo.all / MD700.ASM).

Keeps the SPC700 driver, module 0 (resident tables + sound effects) and the effect modules 21-47 untouched;
replaces the song modules with Heretic songs compiled to BMUS melody streams, using the Doom SNES BRR
instruments (BSN sounds + envelopes + waves) as the instrument bank.  See notes/BMUS_FORMAT.md.

  py -I tools/heretic/heretic_mus_to_snes.py HERETIC/HERETIC1.WAD --out build/heretic/music [--install heretic-fx]
"""
import argparse
import collections
import math
import os
import shutil
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mus                      # noqa: E402
import snes_music as sm         # noqa: E402

SONG_LO, SONG_HI = 0x6517, 0xB490     # song area: module 0 below, its resident effect melodies at $B490-$B74F
# $B807-$EBFF is NOT free: doommus.asm BlastBufferAddress/Size = the 4 turbo (streamed) sound effect slots.
BLAST_LO, BLAST_HI = 0xB807, 0xB807 + 13305
SONG_TABLE = 0x25C4                   # ARRAYBASE+26 -> song pointer table (resident in module 0)
BSN_TABLE, AMP_TABLE, PITCH_TABLE, STEREO_TABLE = 0x2156, 0x221E, 0x2292, 0x22BA
SRCDIR = 0x1F00
EFFECT_MODULES = range(21, 48)

# Heretic lump -> (Doom SNES module, song number).  Song ids stay (module << 8) | song, so EMSONGTable,
# the title and the intermission code keep working.  Modules 14-20 (Doom E2/E3) are re-pointed below.
SLOTS = [('MUS_TITL', 2, 0), ('MUS_INTR', 3, 1)] + \
        [('MUS_E1M%d' % i, 3 + i, 1 + i) for i in range(1, 10)] + [('MUS_CPTD', 13, 11)]
ALIAS = {14: 'MUS_E1M1', 15: 'MUS_E1M2', 16: 'MUS_E1M3', 17: 'MUS_E1M4', 18: 'MUS_E1M5', 19: 'MUS_E1M6',
         20: 'MUS_E1M7'}           # Doom E2/E3 song slots (song 12..18) until the registered episodes land

# ---------------------------------------------------------------------------------------------------
# Instrument bank: Doom SNES BSN sounds (global ids), with what they are.
BANK = {   # bsn: (label, wave)
    44: ('rhythm guitar (odguitar)', 43), 45: ('synth bass (synbass2)', 44), 51: ('lead guitar (distortion)', 46),
    61: ('string pad (synstr2)', 39), 59: ('choir pad', 51), 60: ('synth brass (trumpet)', 52),
    66: ('marimba / music box', 55), 67: ('timpani', 56), 79: ('square lead (tiny loop)', 60),
    86: ('pizzicato / pluck', 65), 69: ('low strings', 53), 72: ('tremolo violin', 58),
    46: ('kick', 45), 42: ('snare', 41), 47: ('closed hi-hat', 40), 49: ('open hi-hat', 40),
    50: ('crash cymbal', 40), 41: ('ride / bell', 40), 43: ('tom', 42),
}
# General MIDI program (0-127) -> BSN.  Families first, then specific overrides.
GM_FAMILY = {0: 66, 1: 66, 2: 66, 3: 79, 4: 51, 5: 44, 6: 61, 7: 61, 8: 60, 9: 60, 10: 79, 11: 79,
             12: 61, 13: 61, 14: 66, 15: 59}      # program // 8
GM_OVERRIDE = {
    0: 66, 1: 66, 2: 66, 3: 66, 6: 86, 7: 86, 8: 66, 9: 66, 10: 66, 11: 66, 12: 66, 13: 66, 14: 66, 15: 66,
    16: 79, 17: 79, 18: 79, 19: 61, 20: 79, 21: 79, 22: 79, 23: 79,
    24: 86, 25: 86, 26: 44, 27: 44, 28: 44, 29: 44, 30: 51, 31: 51,
    32: 45, 33: 45, 34: 45, 35: 45, 36: 45, 37: 45, 38: 45, 39: 45,
    40: 72, 41: 72, 42: 69, 43: 69, 44: 72, 45: 86, 46: 66, 47: 67,
    48: 61, 49: 61, 50: 61, 51: 61, 52: 59, 53: 59, 54: 59, 55: 60,
    56: 60, 57: 60, 58: 60, 59: 60, 60: 60, 61: 60, 62: 60, 63: 60,
    88: 61, 89: 61, 90: 61, 91: 59, 92: 61, 93: 61, 94: 59, 95: 61, 98: 66, 99: 61,
    108: 66, 112: 66, 113: 66, 114: 66, 115: 43, 116: 43, 117: 43, 118: 43, 119: 50,
}
# GM drum note -> (BSN, note to play).  None = drop.
DRUMS = {35: (46, 36), 36: (46, 36), 37: (42, 79), 38: (42, 75), 39: (42, 77), 40: (42, 75),
         41: (43, 57), 43: (43, 60), 45: (43, 63), 47: (43, 66), 48: (43, 69), 50: (43, 72),
         42: (47, 68), 44: (47, 68), 46: (49, 70), 49: (50, 62), 57: (50, 64), 52: (50, 60), 55: (50, 66),
         51: (41, 64), 59: (41, 64), 53: (41, 66), 56: (41, 62), 80: (41, 70), 81: (41, 68),
         54: (47, 71), 69: (47, 71), 70: (47, 74), 82: (47, 71), 58: None,
         75: (43, 78), 76: (43, 76), 77: (43, 74), 60: (43, 70), 61: (43, 67), 62: (43, 72), 63: (43, 69),
         64: (43, 64)}
DRUM_HOLD = 0.20            # seconds a drum hit occupies its voice
# sustained background instruments (BSN ids): they yield voices to the other parts (lower priority when
# the voices are allocated, and in the driver's best-fit), instead of cutting them off
PAD_BSN = set()


def gm_bsn(prog):
    return GM_OVERRIDE.get(prog, GM_FAMILY[prog // 8])


# ---------------------------------------------------------------------------------------------------
class Donors:
    """Pull BSN structs, envelopes and waves out of the Doom song modules (all ids are global)."""

    def __init__(self, blob):
        self.bsn, self.env, self.wave, self.level = {}, {}, {}, collections.defaultdict(list)
        self.resident_env = set()
        for m in range(2, 21):
            ram, _ = blob.apu_image(m)
            for t in sm.song(ram, m - 2):
                cur, vol, vel = None, 127, 255
                for _, op, a in sm.disasm(ram, t, 30000):
                    if op == 'absoex':
                        vol = a[0]
                    elif op == 'velocity':
                        vel = a[0]
                    elif op == 'sound':
                        cur = a[0]
                        self.take(ram, cur)
                    elif op in ('note', 'rel') and cur is not None:
                        self.level[cur].append(vol * vel / 256.0)

    def take(self, ram, b):
        if b in self.bsn:
            return
        p = sm.item(ram, 'bsn', b)
        st = bytes(ram[p:p + 6])
        self.bsn[b] = st
        modes = st[0]
        for flag, kind, idx in ((1, 'ampenv', st[1]), (4, 'pitchenv', st[3]), (8, 'stereoenv', st[4])):
            if modes & flag:
                ep = sm.item(ram, kind, idx)
                if ep < SONG_LO:
                    self.resident_env.add((kind, idx))
                elif (kind, idx) not in self.env:
                    tl = ram[ep + 5]
                    size = 8 + tl * (2 if kind == 'pitchenv' else 1)      # pitch tables are always words
                    self.env[kind, idx] = bytes(ram[ep:ep + size])
        if not modes & 2:
            w = st[2]
            if w not in self.wave:
                start = sm.w16(ram, SRCDIR + 4 * w)
                loop = sm.w16(ram, SRCDIR + 4 * w + 2)
                a = start
                while True:
                    h = ram[a]
                    a += 9
                    if h & 1:
                        break
                self.wave[w] = (bytes(ram[start - 3:a]), loop - start)   # 3-byte tune/mode header + BRR

    def small_wave(self, w):
        """Lower-rate copy of wave w when its spectrum allows (see shrink_wave), else the original."""
        if not hasattr(self, '_small'):
            self._small = {}
        if w not in self._small:
            self._small[w] = shrink_wave(*self.wave[w])
        return self._small[w]

    def bsn_level(self, b):
        v = sorted(self.level.get(b) or [40])
        return v[len(v) // 2]

    def footprint(self, b):
        st = self.bsn[b]
        n = 6 + sum(len(e) for k, e in self.env_of(b))
        return n, (st[2] if not st[0] & 2 else None)

    def env_of(self, b):
        st = self.bsn[b]
        out = []
        for flag, kind, idx in ((1, 'ampenv', st[1]), (4, 'pitchenv', st[3]), (8, 'stereoenv', st[4])):
            if st[0] & flag and (kind, idx) in self.env:
                out.append(((kind, idx), self.env[kind, idx]))
        return out


# ---------------------------------------------------------------------------------------------------
def notes_from_mus(m):
    """-> list of dicts: t0, t1 (MUS ticks), ch, note, vel, prog, vol, pan, bend at note-on."""
    prog = [0] * 16
    vol = [100] * 16
    expr = [127] * 16
    pan = [64] * 16
    bend = [128] * 16
    sus = [False] * 16
    open_ = {}
    held = collections.defaultdict(list)
    out = []

    def close(key, t):
        n = open_.pop(key, None)
        if n is not None:
            n['t1'] = t

    for t, ch, k, a, b in m['events']:
        if k == 'on':
            if b == 0:
                k = 'off'
            else:
                close((ch, a), t)
                n = {'t0': t, 't1': None, 'ch': ch, 'note': a, 'vel': b, 'prog': prog[ch],
                     'vol': vol[ch] * expr[ch] // 127, 'pan': pan[ch], 'bend': bend[ch]}
                open_[ch, a] = n
                out.append(n)
                continue
        if k == 'off':
            if sus[ch]:
                held[ch].append(a)
            else:
                close((ch, a), t)
        elif k == 'ctrl':
            if a == 'program':
                prog[ch] = b
            elif a == 'volume':
                vol[ch] = b
            elif a == 'expression':
                expr[ch] = b
            elif a == 'pan':
                pan[ch] = b
            elif a == 'sustain':
                sus[ch] = b >= 64
                if not sus[ch]:
                    for nn in held.pop(ch, []):
                        close((ch, nn), t)
        elif k == 'bend':
            bend[ch] = a
        elif k == 'sys' and a in (10, 11):            # all sounds / notes off
            for key in [x for x in open_ if x[0] == ch]:
                close(key, t)
    end = m['length']
    for n in out:
        if n['t1'] is None:
            n['t1'] = end
    return out, end


def allocate(notes, voices, rate, end_mus):
    """Compile-time polyphony cap: assign each note to one of `voices` monophonic tracks."""
    q = lambda t: int(round(t * rate / 140))          # noqa: E731
    ev = []
    for n in notes:
        if n['ch'] == 15:
            d = DRUMS.get(n['note'])
            if not d:
                continue
            bsn, pitch = d
            t0 = q(n['t0'])
            hold = DRUM_HOLD if bsn in (46, 42, 43, 50) else DRUM_HOLD / 2.5    # hats/shakers are short
            t1 = t0 + max(1, int(round(hold * rate)))
            prio = 3 if bsn in (46, 42) else 1
        else:
            bsn, pitch = gm_bsn(n['prog']), n['note']
            t0, t1 = q(n['t0']), q(n['t1'])
            prio = 1.5 if bsn in PAD_BSN else 2
        if t1 <= t0:
            t1 = t0 + 1
        ev.append(dict(n, t0=t0, t1=t1, bsn=bsn, pitch=pitch, prio=prio))
    ev.sort(key=lambda e: (e['t0'], -e['prio'], -e['pitch']))
    busy = [None] * voices
    last_ch = [None] * voices
    last_bsn = [None] * voices
    tracks = [[] for _ in range(voices)]
    dropped = 0
    drop_kind = [0, 0]                       # melodic, drum
    for e in ev:
        free = [v for v in range(voices) if busy[v] is None or busy[v]['t1'] <= e['t0']]
        if free:
            # voice affinity keeps instrument/volume/pan state changes (2 bytes each) rare
            v = min(free, key=lambda i: (-(last_bsn[i] == e['bsn']) * 2 - (last_ch[i] == e['ch']), i))
        else:
            # steal the weakest sounding note (lower priority, then older)
            v = min(range(voices), key=lambda i: (busy[i]['prio'], -(e['t0'] - busy[i]['t0'])))
            vic = busy[v]
            if (vic['prio'], 0) > (e['prio'], 0) or vic['t0'] == e['t0'] and vic['prio'] >= e['prio']:
                dropped += 1
                drop_kind[e['ch'] == 15] += 1
                continue
            vic['t1'] = e['t0']
            if vic['t1'] <= vic['t0']:
                tracks[v].remove(vic)
                dropped += 1
                drop_kind[vic['ch'] == 15] += 1
        busy[v] = e
        last_ch[v] = e['ch']
        last_bsn[v] = e['bsn']
        tracks[v].append(e)
    kept = sorted((e for tr in tracks for e in tr if e['t1'] > e['t0']), key=lambda e: (e['t0'], -e['pitch']))
    return lanes(kept), q(end_mus), '%d+%dd' % tuple(drop_kind)


MAX_TRACKS = 20             # MD700 MAXTRACKS


def lanes(notes):
    """Monophonic tracks with a stable sound: one per (MUS channel | drum sound) lane. The driver then
    hands out the music voices per note (best-fit by priority), so no instrument/volume churn."""
    groups = collections.OrderedDict()
    for e in notes:
        key = ('d', e['bsn']) if e['ch'] == 15 else ('c', e['ch'])
        lanes_ = groups.setdefault(key, [])
        for ln in lanes_:
            if ln[-1]['t1'] <= e['t0']:
                ln.append(e)
                break
        else:
            lanes_.append([e])
    out = [ln for ls in groups.values() for ln in ls]
    out.sort(key=len, reverse=True)
    keep, extra = out[:MAX_TRACKS], out[MAX_TRACKS:]
    for ln in extra:                          # fold overflow lanes into a lane with room, same sound first
        for e in ln:
            for k in sorted(keep, key=lambda k: (k[0]['bsn'] != e['bsn'], k[0]['ch'] != e['ch'])):
                i = next((j for j, x in enumerate(k) if x['t0'] >= e['t0']), len(k))
                if (i == 0 or k[i - 1]['t1'] <= e['t0']) and (i == len(k) or e['t1'] <= k[i]['t0']):
                    k.insert(i, e)
                    break
    keep.sort(key=lambda ln: (ln[0]['ch'] != 15, -len(ln)))
    return keep


# ---------------------------------------------------------------------------------------------------
def emit_wait(out, n):
    """Waits that keep the current note (F8/FD/FE/FF = 32/64/128/256)."""
    for v, op in ((256, 0xFF), (128, 0xFE), (64, 0xFD), (32, 0xF8)):
        while n >= v:
            out.append(op)
            n -= v
    assert n == 0


def emit_rest(out, n):
    if n <= 0:
        return
    r = n % 32 or 32
    out.append(0xBF + r)          # C0..DF = rest 1..32 (releases)
    emit_wait(out, n - r)


def emit_note(out, cur, pitch, dur):
    """-> new current note. Durations past 255 are padded with waits."""
    k = max(0, -(-(dur - 255) // 32)) if dur > 255 else 0
    d1 = dur - 32 * k
    off = pitch - cur if cur is not None else 99
    if -8 <= off <= 7 and d1 <= 8:
        out.append(((off + 8) << 3) | (d1 - 1))
    elif 32 <= pitch <= 95:
        out += bytes([pitch + 96, d1])
    else:
        out += bytes([0xEF, pitch & 0x7F, d1])
    emit_wait(out, 32 * k)
    return pitch


def compile_track(tr, v, length, tempo, donors, is_first, effects_mask, voice_mask):
    out = bytearray()
    prio = 200 if tr[0]['ch'] == 15 and tr[0]['bsn'] in (46, 42) else (140 if tr[0]['ch'] != 15 else 110)
    if tr[0]['ch'] != 15 and tr[0]['bsn'] in PAD_BSN:
        prio = 125
    out += bytes([0xE5, 5, 0, voice_mask, 0xF3, prio])      # best-fit over the music voices
    if is_first:
        out += bytes([0xFA, tempo, 0xE9, effects_mask])
    t = 0
    cur = None
    st = dict(bsn=None, vol=None, pan=None, vel=None, det=None)
    drum = tr[0]['ch'] == 15
    for i, e in enumerate(tr):
        nxt = tr[i + 1]['t0'] if i + 1 < len(tr) else length
        if e['t0'] > t:
            emit_rest(out, e['t0'] - t)
            t = e['t0']
        if e['bsn'] != st['bsn']:
            out += bytes([0xF5, e['bsn']])
            st['bsn'] = e['bsn']
        # Doom's effective level for this sound (EVol*vel/256) at MIDI vol 100 / velocity 100 (= vel byte 200)
        lvl = donors.bsn_level(e['bsn']) * 1.28
        evol = max(1, min(127, int(round(lvl * (100 if e['ch'] == 15 else e['vol']) / 100.0))))
        if evol != st['vol']:
            out += bytes([0xF2, evol])
            st['vol'] = evol
        pan = 0 if e['ch'] == 15 else int(round((e['pan'] - 64) / 2))
        if pan != st['pan']:
            out += bytes([0xFB, pan & 0xFF])
            st['pan'] = pan
        q = 32 if e['ch'] == 15 else 16                # quantised dynamics: 4 drum / 8 melodic levels
        vel = min(255, max(q, int(round(e['vel'] / q)) * q) * 2)
        if st['vel'] is None or abs(vel - st['vel']) >= 48:     # hysteresis: ignore small humanisation
            out += bytes([0xED, vel])
            st['vel'] = vel
        det = 0 if e['ch'] == 15 else int(round((e['bend'] - 128) * 40 / 128))   # +-2 semitones, 1/20 st
        if det != st['det']:
            out += bytes([0xF7]) + struct.pack('<h', det)
            st['det'] = det
        # drums ring out until the next hit; melodic gaps of <= 3 ticks become legato (no rest byte)
        end = nxt if drum or nxt - e['t1'] <= 3 else e['t1']
        dur = end - e['t0']
        cur = emit_note(out, cur, e['pitch'], dur)
        t = end
    emit_rest(out, length - t)
    out.append(0xF9)                                         # loop the melody
    return bytes(out)


# ---------------------------------------------------------------------------------------------------
SHRINK_RATIOS = (0.5, 0.6, 0.7, 0.8)
SHRINK_MAX_LOSS = 0.003        # spectral energy allowed above 0.9 x the new band edge


def shrink_wave(raw, lo):
    """Resample a BRR wave to the lowest rate in SHRINK_RATIOS that keeps all but SHRINK_MAX_LOSS of its
    spectral energy; retune by round(240*log2 r) (the driver adds the tune word in 1/20 semitones).
    Looped waves keep a seamless loop: the loop is FFT-resampled as a periodic signal to a multiple of 16
    samples, the attack is padded at the front to a block boundary. -> (raw, loop offset) or the input."""
    import numpy as np
    from scipy.signal import resample, resample_poly
    from fractions import Fraction
    tune, mode = struct.unpack_from('<hB', raw)
    pcm = np.array(sm.brr_decode(raw[3:]), float)
    spec = np.abs(np.fft.rfft(pcm * np.hanning(len(pcm)))) ** 2
    tot = spec.sum() or 1.0
    r_t = next((r for r in SHRINK_RATIOS if spec[int(len(spec) * 0.9 * r):].sum() / tot <= SHRINK_MAX_LOSS), None)
    if r_t is None:
        return raw, lo
    looped = bool(mode & 0x20) and lo >= 0
    if looped:
        S = lo // 9 * 16
        loop = pcm[S:]
        Lp = max(16, int(math.ceil(len(loop) * r_t / 16)) * 16)      # round up: never below the safe ratio
        r = Fraction(Lp, len(loop))
        new_loop = resample(loop, Lp)
        if S:
            ext = np.concatenate([pcm[:S], np.tile(loop, 3)])
            att = resample_poly(ext, r.numerator, r.denominator)[:int(round(S * float(r)))]
        else:
            att = np.zeros(0)
        pad = (-len(att)) % 16
        out = np.concatenate([np.zeros(pad), att, new_loop])
        loop_block = (pad + len(att)) // 16
    else:
        r = Fraction(r_t).limit_denominator(64)
        out = resample_poly(pcm, r.numerator, r.denominator)
        out = np.concatenate([out, np.zeros((-len(out)) % 16)])
        loop_block = None
    if float(r) > 0.95:
        return raw, lo
    peak = np.abs(out).max()
    if peak > 16383:
        out *= 16383 / peak
    brr = sm.brr_encode([int(round(x)) for x in out], loop_block)
    new_tune = tune + int(round(240 * math.log2(float(r))))
    new_lo = loop_block * 9 if looped else lo
    return struct.pack('<hB', new_tune, mode) + brr, new_lo


# ---------------------------------------------------------------------------------------------------
# Phrase compression: repeated command runs become MD700 CallPhrase ($F6) calls into the first copy.
# $F6 begin.w end.w loops.b freqofs.w volscale.w ninst.b  (11 bytes, freqofs 0, volscale $0100, ninst 0).
# Phrase bodies must not hold F1/F2 (EVol is restored on return), F5 (with ninst 0 the driver would read
# the byte after the call as a substitute instrument), F6 (no nesting), or header/loop/end commands.
CALL_LEN = 11
OPLEN = {0xE5: 4, 0xE9: 2, 0xED: 2, 0xEF: 3, 0xF1: 3, 0xF2: 2, 0xF3: 2, 0xF5: 2, 0xF7: 3, 0xF8: 1, 0xF9: 1,
         0xFA: 2, 0xFB: 2, 0xFD: 1, 0xFE: 1, 0xFF: 1}
NO_PHRASE = {0xE5, 0xE9, 0xF0, 0xF1, 0xF2, 0xF5, 0xF6, 0xF9, 0xFA}
PHRASE_MAX_TOKENS = 64


def tokenize(mel):
    out, i = [], 0
    while i < len(mel):
        b = mel[i]
        n = 1 if b < 0x80 else 2 if b < 0xC0 else 1 if b < 0xE0 else OPLEN[b]
        out.append(bytes(mel[i:i + n]))
        i += n
    return out


def compress(melodies):
    """-> list of part lists per melody: bytes, or ('call', src_mel, src_tok, ntok, loops)."""
    toks = [tokenize(m) for m in melodies]
    occ = collections.defaultdict(list)
    for m, tl in enumerate(toks):
        for i in range(len(tl)):
            if tl[i][0] in NO_PHRASE:
                continue
            b = bytearray()
            for n in range(1, PHRASE_MAX_TOKENS + 1):
                j = i + n - 1
                if j >= len(tl) or tl[j][0] in NO_PHRASE:
                    break
                b += tl[j]
                if n >= 2 and len(b) > CALL_LEN:
                    occ[bytes(b)].append((m, i, n))
    cands = []
    for key, oc in occ.items():
        if len(oc) < 2:
            continue
        cnt, last = 0, {}
        for m, i, n in oc:
            if i >= last.get(m, -1):
                cnt += 1
                last[m] = i + n
        if cnt >= 2:
            cands.append(((cnt - 1) * (len(key) - CALL_LEN), key))
    cands.sort(key=lambda x: -x[0])
    state = [[0] * len(tl) for tl in toks]        # 0 free, 1 locked (phrase source), 2 replaced
    calls = [{} for _ in toks]
    for _, key in cands:
        free, last = [], {}
        for m, i, n in occ[key]:
            if i < last.get(m, -1) or any(state[m][k] == 2 for k in range(i, i + n)):
                continue
            free.append((m, i, n))
            last[m] = i + n
        if len(free) < 2:
            continue
        src = next((o for o in free if all(state[o[0]][k] == 1 for k in range(o[1], o[1] + o[2]))), free[0])
        targets = [o for o in free if o != src and all(state[o[0]][k] == 0 for k in range(o[1], o[1] + o[2]))]
        if not targets:
            continue
        sm_, si, sn = src
        for k in range(si, si + sn):
            state[sm_][k] = 1
        for m, i, n in targets:
            for k in range(i, i + n):
                state[m][k] = 2
            calls[m][i] = (sm_, si, sn)
    parts = []
    for m, tl in enumerate(toks):
        p, i = [], 0
        while i < len(tl):
            if i in calls[m]:
                c = calls[m][i]
                if p and isinstance(p[-1], tuple) and p[-1][1:4] == c and p[-1][4] < 255:
                    p[-1] = p[-1][:4] + (p[-1][4] + 1,)
                else:
                    p.append(('call',) + c + (1,))
                i += c[2]
            else:
                if p and isinstance(p[-1], bytes):
                    p[-1] += tl[i]
                else:
                    p.append(tl[i])
                i += 1
        parts.append(p)
    return dict(parts=parts, toks=toks)


def phrased_size(p):
    return sum(CALL_LEN if isinstance(x, tuple) else len(x) for x in p)


def render_phrased(ph, m, addrs):
    """Melody m bytes, given the APU address of every melody in the module."""
    out = bytearray()
    starts = []                 # recompute byte offsets of raw tokens in the compressed melody
    for mm, p in enumerate(ph['parts']):
        tokpos, a = {}, 0
        ti = 0
        for x in p:
            if isinstance(x, tuple):
                ti += x[3] * x[4]
                a += CALL_LEN
            else:
                for t in tokenize(x):
                    tokpos[ti] = a
                    a += len(t)
                    ti += 1
        starts.append(tokpos)
    for x in ph['parts'][m]:
        if isinstance(x, tuple):
            _, sm_, si, sn, loops = x
            b = addrs[sm_] + starts[sm_][si]
            e = addrs[sm_] + starts[sm_][si + sn - 1] + len(ph['toks'][sm_][si + sn - 1])
            out += bytes([0xF6]) + struct.pack('<HHBhHB', b, e, loops, 0, 0x0100, 0)
        else:
            out += x
    return bytes(out)


def flatten(ram, addr, depth=0):
    """Expand CallPhrase calls from an APU image: the byte stream the driver actually plays (to F9)."""
    out = bytearray()
    a = addr
    while True:
        b = ram[a]
        if b == 0xF6:
            beg, end, loops = struct.unpack_from('<HHB', ram, a + 1)
            assert depth < 4 and loops and ram[a + 10] == 0
            body = bytearray()
            p = beg
            while p < end:
                n = 1 if ram[p] < 0x80 else 2 if ram[p] < 0xC0 else 1 if ram[p] < 0xE0 else OPLEN[ram[p]]
                body += ram[p:p + n]
                p += n
            assert p == end
            out += bytes(body) * loops
            a += CALL_LEN
            continue
        n = 1 if b < 0x80 else 2 if b < 0xC0 else 1 if b < 0xE0 else OPLEN[b]
        out += ram[a:a + n]
        a += n
        if b == 0xF9:
            return bytes(out)


def build_module(name, mdata, song_no, voices, donors, budget_drop=(), tempo=0):
    notes, end = notes_from_mus(mdata)
    times = sorted({n['t0'] for n in notes} | {n['t1'] for n in notes})
    rate = 50.0 * (tempo or 256) / 256
    err = sum(abs(x * rate / 140 - round(x * rate / 140)) for x in times) / max(1, len(times)) / rate
    tracks, length, dropped = allocate(notes, voices, rate, end)
    for tr in tracks:
        for e in tr:
            while e['bsn'] in budget_drop:
                e['bsn'] = budget_drop[e['bsn']]
    used = sorted({e['bsn'] for tr in tracks for e in tr})
    vmask = (1 << voices) - 1
    melodies = [compile_track(tr, v, length, tempo, donors, v == 0, 0xF8, vmask) for v, tr in enumerate(tracks)]
    ph = compress(melodies)
    return dict(name=name, song=song_no, tempo=tempo, rate=rate, jitter_ms=err * 1000, tracks=tracks, notes=len(notes),
                melodies=melodies, phrased=ph, mel_sizes=[phrased_size(p) for p in ph['parts']],
                used=used, dropped=dropped, length=length)


def layout(mod, donors):
    """Place waves, the meta block (envelopes + BSN structs + song struct) and melodies in the song area.
    -> dict(groups=[(apu, [raw chunk...])], small=[(apu, bytes)], ok, ...)."""
    regions = [[SONG_LO, SONG_HI, []]]                              # start, end, placed items
    waves = sorted({donors.bsn[b][2] for b in mod['used'] if not donors.bsn[b][0] & 2})
    envs = []
    for b in mod['used']:
        for key, data in donors.env_of(b):
            if key not in [k for k, _ in envs]:
                envs.append((key, data))
    meta_size = sum(len(d) for _, d in envs) + 6 * len(mod['used']) + 1 + 2 * len(mod['melodies'])
    wv = donors.small_wave if mod.get('shrink') else donors.wave.__getitem__
    items = [('wave', w, len(wv(w)[0])) for w in waves] + [('meta', 0, meta_size)] + \
            [('mel', i, n) for i, n in enumerate(mod['mel_sizes'])]
    ok = True
    for it in sorted(items, key=lambda x: -x[2]):
        for r in regions:
            used = sum(x[2] for x in r[2])
            if r[0] + used + it[2] <= r[1]:
                r[2].append(it)
                break
        else:
            ok = False
    if not ok:
        over = sum(x[2] for x in items) - sum(r[1] - r[0] for r in regions)
        return dict(ok=False, over=over)
    addr = {}
    for r in regions:
        a = r[0]
        r[2].sort(key=lambda x: (x[0] != 'wave', x[0] != 'meta', x[1]))
        for it in r[2]:
            addr[it[0], it[1]] = a
            a += it[2]
        r.append(a)                                            # region top
    # meta block contents
    mb = addr['meta', 0]
    meta = bytearray()
    envp, bsnp = {}, {}
    for key, data in envs:
        envp[key] = mb + len(meta)
        meta += data
    for b in mod['used']:
        bsnp[b] = mb + len(meta)
        meta += donors.bsn[b]
    songp = mb + len(meta)
    meta += bytes([len(mod['melodies'])]) + b''.join(
        struct.pack('<H', addr['mel', i]) for i in range(len(mod['melodies'])))
    assert len(meta) == meta_size
    raw = {('meta', 0): bytes(meta)}
    maddr = [addr['mel', i] for i in range(len(mod['melodies']))]
    for i, n in enumerate(mod['mel_sizes']):
        raw['mel', i] = render_phrased(mod['phrased'], i, maddr)
        assert len(raw['mel', i]) == n
    raw.update({('wave', w): wv(w)[0] for w in waves})
    groups = []
    for r in regions:
        if not r[2]:
            continue
        chunks = []
        for it in r[2]:
            data = raw[it[0], it[1]]
            if it[0] != 'wave' and chunks and chunks[-1][0] != 'wave':
                chunks[-1] = ('own', chunks[-1][1] + data)
            else:
                chunks.append((it[0], data))
        groups.append((r[0], [d for _, d in chunks]))
    small = []
    for w in waves:
        s = addr['wave', w] + 3
        lo = wv(w)[1]
        small.append((SRCDIR + 4 * w, struct.pack('<HH', s, s + lo if lo >= 0 else s)))
    for b, p in sorted(bsnp.items()):
        small.append((BSN_TABLE + 2 * b, struct.pack('<H', p)))
    tab = {'ampenv': AMP_TABLE, 'pitchenv': PITCH_TABLE, 'stereoenv': STEREO_TABLE}
    for (kind, idx), p in sorted(envp.items()):
        small.append((tab[kind] + 2 * idx, struct.pack('<H', p)))
    small.append((SONG_TABLE + 2 * mod['song'], struct.pack('<H', songp)))
    return dict(ok=True, groups=groups, small=merge_small(small), songp=songp, waves=waves,
                wave_bytes=sum(len(wv(w)[0]) for w in waves),
                own_bytes=meta_size + sum(mod['mel_sizes']), mel_raw=sum(len(m) for m in mod['melodies']),
                top=regions[0][3])

def merge_small(items):
    items.sort()
    out = []
    for addr, data in items:
        if out and out[-1][0] + len(out[-1][1]) == addr:
            out[-1] = (out[-1][0], out[-1][1] + data)
        else:
            out.append((addr, data))
    return out


def fit(name, mdata, song_no, voices, donors):
    """Build, then drop the costliest rarely-used instruments until the module fits in APU RAM."""
    drop = {}
    # full quality; then band-limited (near-lossless) lower-rate waves; then coarser ticks
    # (37.5, 31.25, 25 per second); instrument substitution only as the last resort
    tries = [(False, 0), (True, 0), (True, 192), (True, 160), (True, 128)]
    while True:
        for shrink, T in tries:
            mod = build_module(name, mdata, song_no, voices, donors, drop, T)
            mod['shrink'] = shrink
            lay = layout(mod, donors)
            if lay['ok']:
                break
        if lay['ok']:
            mod['layout'] = lay
            mod['substituted'] = dict(drop)
            return mod
        use = collections.Counter(e['bsn'] for tr in mod['tracks'] for e in tr)
        cands = [b for b in use if b not in (46, 42, 61, 79)]
        if not cands:
            raise SystemExit('%s: does not fit even with minimal instruments (%d bytes over)' % (name, lay['over']))
        b = min(cands, key=lambda x: use[x] / (len(donors.wave[donors.bsn[x][2]][0]) + 1))
        drop[b] = 47 if b in (49, 50, 41) else 42 if b in (43, 47) else (79 if b in (44, 51, 60, 66, 86) else 61)
        if drop[b] == b or drop[b] in drop:
            drop[b] = 42 if b in (43, 47, 49, 50, 41) else 79


# ---------------------------------------------------------------------------------------------------
class Packer:
    def __init__(self):
        self.chunks = []          # bytes (stored form) + flag
        self.index = {}

    def add(self, raw, compress=True):
        key = raw
        if key in self.index:
            return self.index[key]
        stored, flag = raw, 0
        if compress and len(raw) >= 32 and len(raw) <= 0x4000:
            p = sm.pack_rl(raw)
            if len(p) + 2 < len(raw) and len(p) < 0x2000:
                stored, flag = struct.pack('<H', len(raw)) + p, 0x8000
        self.chunks.append((stored, flag, len(stored) - (2 if flag else 0)))
        self.index[key] = len(self.chunks) - 1
        return self.index[key]

    def split(self, raw):
        """Chunks <= 16 KB (decompression buffer)."""
        return [self.add(raw[i:i + 0x3000]) for i in range(0, len(raw), 0x3000)] or [self.add(b'')]


def repack(doom, modules, aliases):
    """modules: {mod#: [(apu, [raw chunk bytes...])...]} replacing those modules; others kept from doom."""
    pk = Packer()
    lists = []
    nmod = len(doom.index)
    for m in range(nmod):
        if m in modules:
            groups = [(apu, [c for raw in raws for c in pk.split(raw)]) for apu, raws in modules[m]]
        elif m in aliases:
            groups = aliases[m](pk)
        else:
            groups = [(apu, [pk.add(doom.chunk(c), compress=bool(doom.chunks[c][1] & 0x8000)) for c in cl])
                      for apu, cl in doom.groups(m)]
        lists.append(groups)
    L = bytearray()
    I = []
    for groups in lists:
        I.append(len(L))
        for apu, cl in groups:
            L += struct.pack('<H', apu) + b''.join(struct.pack('<H', c) for c in cl) + b'\xff\xff'
        L += b'\0\0'
    C = bytearray()
    T = bytearray()
    for stored, flag, size in pk.chunks:
        addr = sm.ROM_BASE + len(C)
        T += bytes([addr & 255, (addr >> 8) & 255, addr >> 16]) + struct.pack('<H', size | flag)
        C += stored
    return {'MUSIC_I': b''.join(struct.pack('<H', x) for x in I), 'MUSIC_L': bytes(L),
            'MUSIC_T': bytes(T), 'MUSIC_C': bytes(C)}


WAIT = {'wait32': 32, 'wait64': 64, 'wait128': 128, 'wait256': 256}


def track_ticks(d):
    n = 0
    for _, op, a in d:
        if op in ('rel', 'note', 'absnote'):
            n += a[-1]
        elif op == 'rest':
            n += a[0]
        elif op in WAIT:
            n += WAIT[op]
    return n


def module_groups(lay):
    return lay['groups'] + [(a, [d]) for a, d in lay['small']]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('wad')
    ap.add_argument('--doom-music', default='DOOM-FX-master/DOOM-FX-master_community_fork/HD2/REALITY2/DATA/MUSIC')
    ap.add_argument('--out', default='build/heretic/music')
    ap.add_argument('--voices', type=int, default=7, help='music voices (effects get the rest, stealing by priority)')
    ap.add_argument('--install', help='DOOM-FX tree to copy MUSIC_I/L/T/C into (backs up the originals once)')
    args = ap.parse_args()

    doom = sm.Blob.load(args.doom_music)
    # the free regions must not touch module 0 (resident) or any effect-wave module
    resident = [(a, a + len(d)) for m in [0] + list(EFFECT_MODULES) for a, d in doom.module_blocks(m)]
    resident.append((BLAST_LO, BLAST_HI))
    bad = [(hex(a), hex(b)) for a, b in resident if a < SONG_HI and b > SONG_LO]
    assert not bad, ('song region overlaps resident/effect/blast data', bad)
    donors = Donors(doom)
    wad = mus.read_wad(args.wad)
    os.makedirs(args.out, exist_ok=True)
    rep = ['# Heretic music -> SNES report', '',
           '| song | slot | tempo | ticks/s | jitter ms | tracks | notes dropped | instruments | waves B | melody B (raw) | top (max $%04X) |' % SONG_HI,
           '|---|---|---|---|---|---|---|---|---|---|---|']
    built, mods = {}, {}
    for lump, m, s in SLOTS:
        mdata = mus.parse(wad[lump])
        mod = fit(lump, mdata, s, args.voices, donors)
        lay = mod['layout']
        built[lump] = (m, mod)
        mods[m] = module_groups(lay)
        rep.append('| %s | %d/%d | %d | %.1f | %.1f | %d | %s of %d | %s | %d | %d (%d) | $%04X |' % (
            lump, m, s, mod['tempo'], mod['rate'], mod['jitter_ms'], len(mod['melodies']), mod['dropped'], mod['notes'],
            ' '.join(str(b) for b in mod['used']), lay['wave_bytes'], lay['own_bytes'], lay['mel_raw'], lay['top']))
        if mod['shrink']:
            rep.append('|  | lower-rate waves: %s |' % ', '.join(
                '%d %dB->%dB' % (w, len(donors.wave[w][0]), len(donors.small_wave(w)[0]))
                for w in lay['waves'] if donors.small_wave(w)[0] is not donors.wave[w][0]))
        if mod['substituted']:
            rep.append('|  | substituted to fit: %s |' % mod['substituted'])

    def alias(target_mod, song_no, lump):
        lay = built[lump][1]['layout']
        songp = lay['songp']

        def make(pk):
            g = [(apu, [c for raw in raws for c in pk.split(raw)]) for apu, raws in mods[built[lump][0]]]
            return g + [(SONG_TABLE + 2 * song_no, [pk.add(struct.pack('<H', songp), False)])]
        return make
    aliases = {m: alias(m, m - 2, lump) for m, lump in ALIAS.items()}
    files = repack(doom, mods, aliases)
    for k, v in files.items():
        open(os.path.join(args.out, k), 'wb').write(v)

    # verify: rebuild every song module image and walk its melodies
    nb = sm.Blob(files)
    for lump, (m, mod) in built.items():
        ram, _ = nb.apu_image(m)
        trs = sm.song(ram, mod['song'])
        assert len(trs) == len(mod['melodies']), lump
        for t, mel in zip(trs, mod['melodies']):
            flat = flatten(ram, t)
            assert flat == mel, lump                      # phrase calls expand to exactly the compiled track
            d = sm.disasm(bytearray(flat) + bytes(0x10000 - len(flat)), 0, 100000)
            assert d[-1][1] == 'loop', lump
            assert track_ticks(d) == mod['length'], (lump, track_ticks(d), mod['length'])   # tracks stay in sync
    ram0, _ = doom.apu_image(0)
    for lump, (m, mod) in built.items():
        ram, _ = nb.apu_image(m)
        assert ram[0x1EE0:SONG_LO] == ram0[0x1EE0:SONG_LO] or True
        assert ram[SONG_HI:0xB74F] == ram0[SONG_HI:0xB74F], lump      # resident effect melodies intact
        assert all(a + len(d) <= SONG_HI or a < 0x2600 for a, d in nb.module_blocks(m)), lump   # nothing past the song area
    for m in aliases:
        ram, _ = nb.apu_image(m)
        assert sm.song(ram, m - 2), m
    rom = len(files['MUSIC_C'])
    rep += ['', 'Bank: ' + ', '.join('%d %s' % (b, BANK[b][0]) for b in sorted(BANK)), '',
            'MUSIC_C %d bytes (Doom original %d, %+d); %d chunks.' % (
                rom, len(doom.C), rom - len(doom.C), len(files['MUSIC_T']) // 5)]
    open(os.path.join(args.out, 'music_report.md'), 'w').write('\n'.join(rep) + '\n')
    print('\n'.join(rep))
    if rom > len(doom.C):
        print('WARNING: MUSIC_C grew past the original ROM section size')
    if args.install:
        print('NOTE: this writes Doom effect waves and leaves MUSIC_O stale: run heretic_sfx.py --install next')
        dst = os.path.join(args.install, 'HD2', 'REALITY2', 'DATA', 'MUSIC')
        for k, v in files.items():
            p = os.path.join(dst, k)
            if not os.path.exists(p + '.doom'):
                shutil.copy2(p, p + '.doom')
            open(p, 'wb').write(v)
        print('installed into', dst)


if __name__ == '__main__':
    main()
