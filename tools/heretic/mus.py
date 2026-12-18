"""DMX MUS reader (Doom/Heretic music lumps) -> absolute-time event list at 140 Hz."""
import struct

GM_NAMES = ("AcPiano BrPiano ElGrand HonkyTonk EPiano1 EPiano2 Harpsichord Clavinet Celesta Glocken MusicBox "
            "Vibraphone Marimba Xylophone TubBells Dulcimer DrawOrgan PercOrgan RockOrgan ChurchOrgan ReedOrgan "
            "Accordion Harmonica TangoAcc NylonGtr SteelGtr JazzGtr CleanGtr MutedGtr OverdrGtr DistGtr GtrHarm "
            "AcBass FingerBass PickBass Fretless SlapBass1 SlapBass2 SynBass1 SynBass2 Violin Viola Cello "
            "Contrabass TremStr Pizzicato Harp Timpani Strings1 Strings2 SynStr1 SynStr2 ChoirAahs VoiceOohs "
            "SynVoice OrchHit Trumpet Trombone Tuba MutedTrumpet FrHorn Brass SynBrass1 SynBrass2 SopSax AltoSax "
            "TenorSax BariSax Oboe EngHorn Bassoon Clarinet Piccolo Flute Recorder PanFlute Bottle Shakuhachi "
            "Whistle Ocarina Square Saw Calliope Chiff Charang Voice Fifths BassLead NewAge Warm Polysynth "
            "ChoirPad Bowed Metallic Halo Sweep Rain Soundtrack Crystal Atmosphere Brightness Goblins Echoes "
            "SciFi Sitar Banjo Shamisen Koto Kalimba Bagpipe Fiddle Shanai TinkleBell Agogo SteelDrums "
            "Woodblock TaikoDrum MelodicTom SynthDrum RevCymbal FretNoise Breath Seashore Bird Telephone "
            "Helicopter Applause Gunshot").split()

# controller numbers (event type 4) -> meaning
CTRL = {0: 'program', 1: 'bank', 2: 'mod', 3: 'volume', 4: 'pan', 5: 'expression', 6: 'reverb', 7: 'chorus',
        8: 'sustain', 9: 'soft'}


def parse(data):
    """-> dict(events=[(tick, ch, kind, a, b)], channels=..., instruments=[...], length=ticks).
    kinds: on(note, vel) off(note) bend(0-255, 128 centre) ctrl(name, value) sys(num) ; ch 15 = percussion."""
    if data[:4] != b'MUS\x1a':
        raise ValueError('not a MUS lump')
    slen, sstart, chans, sec, icount = struct.unpack_from('<HHHHH', data, 4)
    instruments = list(struct.unpack_from('<%dH' % icount, data, 16))
    p = sstart
    end = sstart + slen
    t = 0
    lastvel = [127] * 16
    ev = []
    while p < end:
        b = data[p]
        p += 1
        last = b & 0x80
        typ = (b >> 4) & 7
        ch = b & 15
        if typ == 0:
            ev.append((t, ch, 'off', data[p] & 127, 0))
            p += 1
        elif typ == 1:
            n = data[p]
            p += 1
            if n & 0x80:
                lastvel[ch] = data[p] & 127
                p += 1
            ev.append((t, ch, 'on', n & 127, lastvel[ch]))
        elif typ == 2:
            ev.append((t, ch, 'bend', data[p], 0))
            p += 1
        elif typ == 3:
            ev.append((t, ch, 'sys', data[p] & 127, 0))
            p += 1
        elif typ == 4:
            c, v = data[p] & 127, data[p + 1] & 127
            p += 2
            ev.append((t, ch, 'ctrl', CTRL.get(c, c), v))
        elif typ == 5:
            pass
        elif typ == 6:
            break
        else:
            raise ValueError('bad MUS event type 7 at %d' % (p - 1))
        if last:
            d = 0
            while True:
                x = data[p]
                p += 1
                d = (d << 7) | (x & 127)
                if not x & 0x80:
                    break
            t += d
    return {'events': ev, 'channels': chans, 'instruments': instruments, 'length': t}


def read_wad(path):
    """-> dict lump name -> bytes (last wins)."""
    d = open(path, 'rb').read()
    n, off = struct.unpack_from('<II', d, 4)
    out = {}
    for i in range(n):
        lo, sz, nm = struct.unpack_from('<II8s', d, off + 16 * i)
        out[nm.rstrip(b'\0').decode('ascii', 'replace').upper()] = d[lo:lo + sz]
    return out
