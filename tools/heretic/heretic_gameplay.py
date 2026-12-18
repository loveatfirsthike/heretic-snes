"""Heretic gameplay tuning for the DOOM-FX engine sources.

Each patch is applied to the pristine community-fork copy of a source file and written into the
working tree, so the result is reproducible and every tweak is listed here. Only data constants
change (damage dice, pickup amounts); no engine logic is touched.

Damage words are ((multiplier << 8) | range): damage = ((random & range) + 1) * multiplier
(rlmobjects3.a _RLDamageObjectMR).

usage: py tools/heretic/heretic_gameplay.py --fx heretic-fx --fork <community fork>
"""
import argparse
import os

PATCHES = {
    'objdata2.a': [
        # Monster hit points -> PC Heretic spawnhealth (info.c). Ghost variants share their slot.
        ('\nmodLostSoul\n\tdc.w\t100\t', '\nmodLostSoul\n\tdc.w\t40\t'),               # Gargoyle (MT_IMP)
        ('\nmodCacoDemon\n\tdc.w\t550 ; 450', '\nmodCacoDemon\n\tdc.w\t80'),           # Fire Gargoyle (MT_IMPLEADER)
        ('\nmodDemon\n\tdc.w\t140 ; 120', '\nmodDemon\n\tdc.w\t80'),                   # Golem + Ghost (MT_MUMMY)
        ('\nmodTrooper\n\tdc.w\t60 ; 50', '\nmodTrooper\n\tdc.w\t100'),               # Nitrogolem (MT_MUMMYLEADER)
        ('\nmodSergeant\n\tdc.w\t30\t', '\nmodSergeant\n\tdc.w\t200\t'),              # Undead Warrior (MT_KNIGHT)
        ('\nmodSoldier\n\tdc.w\t20\t', '\nmodSoldier\n\tdc.w\t180\t'),                # Disciple (MT_WIZARD)
        ('\nmodBaronOfHell\n\tdc.w\t1200 ; 1000', '\nmodBaronOfHell\n\tdc.w\t700'),    # Iron Lich (MT_HEAD)
        # Gargoyle (LostSoul slot) charge: 3*(1..8) = 3-24 -> 3*(1..4) = 3-12  (Heretic claw: 5-12)
        ('mosLOSTSOUL_DAMAGE\n\tdc.w\t((3<<8)|7)', 'mosLOSTSOUL_DAMAGE\n\tdc.w\t((3<<8)|3)'),
        # Fire Gargoyle (CacoDemon slot) bite: 4*(1..16) = 4-64 -> 4*(1..8) = 4-32
        ('mosCACODEMON_DAMAGE\n\tdc.w\t((4<<8)|15)', 'mosCACODEMON_DAMAGE\n\tdc.w\t((4<<8)|7)'),
        # Fire Gargoyle fireball (FireBall2, CacoDemon only): 6*(1..4) = 6-24 -> 3*(1..4) = 3-12
        ('mosFIREBALL2_DIE\n\tdc.w\t0\n\tdc.w\t((6<<8)|3)', 'mosFIREBALL2_DIE\n\tdc.w\t0\n\tdc.w\t((3<<8)|3)'),
    ],
    'rlweapons3.a': [
        # Player weapons -> PC Heretic PL1 damage (p_pspr.c; HITDICE(n) = n*(1..8))
        # Staff (Fist slot): 5 + (rand & 15) = 5-20               -> 5*(1..4) = 5-20
        ('_RLFireFist', 'rDamage,#((2<<8)|7)', 'rDamage,#((5<<8)|3)'),
        # Gauntlets (ChainSaw slot): HITDICE(2) = 2-16            (was 3*(1..16) = 3-48)
        ('_RLFireChainSaw', 'rDamage,#((3<<8)|15)', 'rDamage,#((2<<8)|7)'),
        # Wand (Pistol slot): 7 + (rand & 7) = 7-14, avg 10.5     -> 4*(1..4) = 4-16, avg 10 (was 3-24)
        ('_RLFirePistol', 'rDamage,#((3<<8)|7)', 'rDamage,#((4<<8)|3)'),
        # Crossbow (ShotGun slot): bolt 10*(1..8) + 2 side bolts 2*(1..8) = avg 63
        #                                                          -> 14*(1..8) = 14-112, avg 63 (was 32-128)
        ('_RLFireShotGun', 'rDamage,#((32<<8)|3)', 'rDamage,#((14<<8)|7)'),
        # Dragon Claw (ChainGun slot): HITDICE(4) = 4*(1..8) already matches; unchanged.
    ],
    'rlmove8.a': [
        # Wand Crystal (Clip slot): 5 -> 10 ammo (Heretic gives 10; the Geode/AmmoBox stays 50)
        ('_IClip\n\tmove\tr4,#5\n', '_IClip\n\tmove\tr4,#10\n'),
    ],
    'rlmove7.a': [
        # Silver Shield (ArmorGreen) gets its own message instead of sharing MegaArmor's
        ('<MegaArmorMsgA\t\t\t; ArmorGreen', '<ArmorMsgA\t\t\t; ArmorGreen'),
        ('<MegaArmorMsgB\t\t\t; ArmorGreen', '<ArmorMsgB\t\t\t; ArmorGreen'),
        ('<MegaArmorMsgC\t\t\t; ArmorGreen', '<ArmorMsgC\t\t\t; ArmorGreen'),
        # Heretic inventory (heretic_hudcode.py): these pickups go into the inventory instead of
        # taking effect. Quartz Flask = Medikit, Shadowsphere = Invisible, Ring = Invulnerable,
        # Torch = LightGoggles. The _IInv* handlers are in rlplayer2.a.
        ('dc.w\t<(_IMediKit)\t\t\t; Medikit', 'dc.w\t<(_IInvFlask)\t\t\t; Medikit'),
        ('dc.w\t<(_IInvulnerable)\t\t; Invulnerable', 'dc.w\t<(_IInvRing)\t\t; Invulnerable'),
        ('dc.w\t<(_IInvisible)\t\t\t; Invisible', 'dc.w\t<(_IInvShadow)\t\t\t; Invisible'),
        ('dc.w\t<(_ILightGoggles)\t\t; LightGoggles', 'dc.w\t<(_IInvTorch)\t\t; LightGoggles'),
    ] + [],          # stair patches appended below
    'rluse2.a': [],
}


def stair_patches(p, var):
    """Stairs: Doom rises 8 units a step, Heretic 106/107 rise 16. heretic_stairs.py sets bit 7 of
    a STAIRS entry's #Sectors byte for 16-unit stairs; the handler masks it off the count and
    rereads it each step to pick the step height (8 << bit)."""
    mask = '\tadd\tr0\t\t\t\t; Drop bit 7 (16-unit step flag)\n\tlob\n\tlsr\n'
    return [
        (f'\tgetb\t\t\t\t\t; Get #Sectors\n\tinc\tr0\n\twith\tr14\t\t\t\t; Next StairData\n\tbra\t{p}3',
         f'\tgetb\t\t\t\t\t; Get #Sectors\n{mask}\tinc\tr0\n\twith\tr14\t\t\t\t; Next StairData\n\tbra\t{p}3'),
        (f'\tgetb\n\tmove\t(<{var}Count),r0\t\t\t; Save Counter\n\tiwt\tr12,#<{p}6',
         f'\tgetb\n{mask}\tmove\t(<{var}Count),r0\t\t\t; Save Counter\n\tiwt\tr12,#<{p}6'),
        (f'\tsbk\n\twith\tr5\t\t\t\t; FloorHeight += 8\n\tadd\t#8\n\tmove\tr10,(<{var}Code)',
         f'\tsbk\n\tmove\tr14,(<{var}Code)\t\t\t; StairData (Height)\n\tinc\tr14\n\tinc\tr14\n'
         f'\tgetb\t\t\t\t\t; #Sectors, bit 7 = 16-unit steps\n\tadd\tr0\n\thib\n\tinc\tr0\n'
         f'\tadd\tr0\n\tadd\tr0\n\tadd\tr0\t\t\t\t; R0 = 8 or 16\n'
         f'\twith\tr5\t\t\t\t; FloorHeight += Step\n\tadd\tr0\n\tmove\tr10,(<{var}Code)'),
    ]


PATCHES['rlmove7.a'] += stair_patches('_GStairs', 'MV')
PATCHES['rluse2.a'] += stair_patches('_UStairs', 'UL')

# Pickup / door messages (RLMSG.A). One 27-character line drawn as three 9-character chunks
# (MSGA/MSGB/MSGC, rldraw2.a), so texts are cut every 9 characters, not at word breaks.
# rlfont holds characters 33-90 only: upper case, digits and punctuation.
MESSAGES = {
    'CLIP': 'WAND CRYSTAL / CLAW ORB',          # Doom bullets = wand + claw ammo
    'BULLETSBOX': 'CRYSTAL GEODE / ENERGY ORB',
    'SHELLS': 'ETHEREAL ARROWS',
    'SHELLSBOX': 'QUIVER OF ETHEREAL ARROWS',
    'ROCKET': 'FLAME ORB',
    'ROCKETSBOX': 'INFERNO ORB',
    'CELL': 'LESSER RUNES',
    'CELLPACK': 'GREATER RUNES',
    'BACKPACK': 'BAG OF HOLDING',
    'SHOTGUN': 'ETHEREAL CROSSBOW',
    'CHAINSAW': 'GAUNTLETS OF NECROMANCER',
    'CHAINGUN': 'DRAGON CLAW',
    'ROCKETGUN': 'PHOENIX ROD',
    'PLASMAGUN': 'HELLSTAFF',
    'BFG': 'FIREMACE',
    'REDKEY': 'GREEN KEY',                      # Heretic green key -> Doom red key slot
    'BLUEKEY': 'BLUE KEY',
    'YELLOWKEY': 'YELLOW KEY',
    'DOORREDLOCKED': 'YOU NEED A GREEN KEY',
    'DOORBLUELOCKED': 'YOU NEED A BLUE KEY',
    'DOORYELLOWLOCKED': 'YOU NEED A YELLOW KEY',
    'STIMPACK': 'CRYSTAL VIAL',
    'MEDIKIT': 'QUARTZ FLASK',
    'HEALTHBONUS': 'HEALTH BONUS',              # Morph Ovum / Time Bomb stand-ins
    'ARMORBONUS': 'ARMOR BONUS',                # Wings / Chaos Device stand-ins
    'ARMOR': 'SILVER SHIELD',
    'MEGAARMOR': 'ENCHANTED SHIELD',
    'SUPERCHARGE': 'MYSTIC URN',
    'INVULNERABLE': 'RING OF INVINCIBILITY',
    'BERSERK': 'TOME OF POWER',
    'INVISIBLE': 'SHADOWSPHERE',
    'COMPUTERMAP': 'MAP SCROLL',
    'LIGHTGOGGLES': 'TORCH',
}


def patch_messages(text):
    """Replace every <BASE>MSGA/B/C definition named in MESSAGES with fresh 9-character chunks."""
    import re
    lines = text.split('\n')
    pat = re.compile(r'^(\w+?)MSG([ABC])\s', re.I)
    keep, seen = [], set()
    for ln in lines:
        m = pat.match(ln)
        if m and m.group(1).upper() in MESSAGES:
            seen.add(m.group(1).upper())
            continue
        keep.append(ln)
    missing = set(MESSAGES) - seen
    assert not missing, missing
    out = [';', ';\t>>>   HERETIC MESSAGES (tools/heretic/heretic_gameplay.py)   <<<', ';']
    for base, msg in MESSAGES.items():
        assert len(msg) <= 27 and all(33 <= ord(c) <= 90 or c == ' ' for c in msg), msg
        for i, part in enumerate('ABC'):
            chunk = msg[9 * i:9 * i + 9]
            out.append("%sMSG%s\tdc.b\t'%s',0" % (base, part, chunk) if chunk else '%sMSG%s\tequ\tNULL' % (base, part))
    return '\n'.join(keep).rstrip('\n') + '\n' + '\n'.join(out) + '\n'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--fx', required=True)
    ap.add_argument('--fork', required=True)
    a = ap.parse_args()
    for name, edits in list(PATCHES.items()) + [('RLMSG.A', 'messages')]:
        src = open(os.path.join(a.fork, 'HD', 'source', name), 'rb').read().decode('latin-1')
        crlf = '\r\n' in src
        text = src.replace('\r\n', '\n')
        if edits == 'messages':
            text = patch_messages(text)
            edits = MESSAGES
        else:
            for e in edits:
                if len(e) == 3:            # (label, old, new): first `old` after the routine label
                    label, old, new = e
                    assert text.count('\n%s\n' % label) == 1, (name, label)
                    i = text.index('\n%s\n' % label)
                    j = text.index(old, i)
                    nxt = text.find('\n_RLFire', i + len(label) + 2)
                    assert nxt == -1 or j < nxt, (name, label, 'match is in the next routine')
                    text = text[:j] + new + text[j + len(old):]
                    continue
                old, new = e
                n = text.count(old)
                assert n == 1, (name, old, n)
                text = text.replace(old, new)
        if crlf:
            text = text.replace('\n', '\r\n')
        open(os.path.join(a.fx, 'HD', 'source', name), 'wb').write(text.encode('latin-1'))
        print('%s: %d patch(es)' % (name, len(edits)))


if __name__ == '__main__':
    main()
