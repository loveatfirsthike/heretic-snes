"""Heretic-style status bar: engine side (art side is heretic_hud.py).

Patches the pristine community-fork sources into heretic-fx:
  rlstatus.i  sprite positions for the Heretic layout (LIFE | AMMO+icon | keys | inventory | ARMOR, gem on chain)
  rlstatus.a  Heretic IN-digit spacing (9 px), keys + ammo icon on OBJ palette 6, 'face' = life gem
              (top 3 OAMs; the other 9 are parked off screen for the inventory later),
              leading zeros hidden, gem X follows health 0..100 along the chain
  rlinit.a    status bar tilemap: each 8x8 tile takes its BG palette (0-7) from rlstatpal.i,
              written by heretic_hud.write_assets
  rlirq.a     re-send OAMs 9-31 after a status update (count digits, gem, inventory icon, numbers)

Inventory (stage 1: Quartz Flask, Shadowsphere, Ring of Invincibility, Torch; Tome + Time Bomb slots ready):
  rlram7.a    GSU: InvCounts/InvSel/... in RAM7B, PlayerInvCount in the GSU->SNES exchange block
  rlram1.a    SNES: _PlayerInv (kept between levels, like ammo), Select-combo state
  rage.a      new game clears the inventory; finishing a level saves it
  rlplayer.i  virtual buttons pjINVUSE/NEXT/PREV (unused low bits of the joypad word)
  rlplayer.a  Select held: L/R = previous/next item, Use = use item (no strafe/use/automap);
              Select tapped alone = automap (sent on release); _RLInitPlayer restores the inventory
  rlplayer2.a GSU: pickup handlers _IInv* (rlmove7.a jump table, heretic_gameplay.py), cycling, use
  rlstatus.a  'face' cell = selected item (icon in rows 1-3, gem in row 0), per-item OBJ palette,
              count digits (2 OAMs taken from the ammo icon, now 24x16) from raw chars in rlinvnum.i

usage: py tools/heretic/heretic_hudcode.py --fx heretic-fx --fork DOOM-FX-master/DOOM-FX-master_community_fork
"""
import argparse
import os
import re
import time

# bar-relative positions (bar is 216x32 at RLStatStartPixX/Y); must match heretic_hud.BAR_*
POS = {
    'StatAmmoPosX': 58, 'StatAmmoPosY': 1,
    'StatHealthPosX': 10, 'StatHealthPosY': 10,
    'StatArmorPosX': 177, 'StatArmorPosY': 10,
    'StatKeyYPosX': 104, 'StatKeyYPosY': 2,       # Heretic yellow (top)
    'StatKeyRPosX': 104, 'StatKeyRPosY': 9,       # engine red = Heretic green (middle)
    'StatKeyBPosX': 104, 'StatKeyBPosY': 16,      # blue (bottom)
    'StatArmsPosX': 60, 'StatArmsPosY': 12,       # ammo icon (24x16) under the ammo count
    'StatFacePosX': 4, 'StatFacePosY': 24,        # life gem (X is set from health at run time)
}
# new equates (bar-relative), appended to rlstatus.i
INV_POS = {
    'StatInvPosX': 128, 'StatInvPosY': 1,         # inventory icon: face cell rows 1-3 (art 24x22), box interior x127-159 y1-22
    'StatInvNumPosX': 150, 'StatInvNumPosY': 15,  # count: two 8x8 chars (4x6 digit at row 1), 5 px apart
}
VM_INVNUMDEF = 0x7C00         # 10 count-digit chars, OBJ name table 2 char $C0 (free 'DEBUG' VRAM)
GEM_X0, GEM_MUL = 4, 220      # gem X = GEM_X0 + h + (h*GEM_MUL >> 8), h = health clamped to 0..100 (0..190)
DIGIT_STEP = 9
HIDDEN_Y = 240
NUMINV, INVMAX = 6, 16        # items: 0 flask, 1 shadowsphere, 2 ring, 3 torch, 4 tome, 5 time bomb
# (icon OBJ palettes + count digit chars come from rlinvnum.i, written by heretic_hud.write_assets)
DUR = {'shadow': 60 * 60, 'ring': 30 * 60, 'torch': 120 * 60}   # VBlanks, as Heretic PC (60/30/120 s)

ZEROS = """
;
;	>>>   HERETIC: HIDE LEADING ZEROS   <<<
;
	ldx	(PlayerAmmo+RLSNESGSUXVarsO)
	bmi	_RLUSB720			; No ammo weapon: digits already hidden
	lda	#StatAmmoPosY
	cpx	#100
	bcs	_RLUSB700
	lda	#MaxViewScanLines
_RLUSB700
	sta	OAMA+(23*4)+oamsY
	lda	#StatAmmoPosY
	cpx	#10
	bcs	_RLUSB710
	lda	#MaxViewScanLines
_RLUSB710
	sta	OAMA+(24*4)+oamsY
_RLUSB720
	ldx	(PlayerHealth+RLSNESGSUXVarsO)
	lda	#StatHealthPosY
	cpx	#100
	bcs	_RLUSB730
	lda	#MaxViewScanLines
_RLUSB730
	sta	OAMA+(26*4)+oamsY
	lda	#StatHealthPosY
	cpx	#10
	bcs	_RLUSB740
	lda	#MaxViewScanLines
_RLUSB740
	sta	OAMA+(27*4)+oamsY
	ldx	(PlayerArmor+RLSNESGSUXVarsO)
	lda	#StatArmorPosY
	cpx	#100
	bcs	_RLUSB750
	lda	#MaxViewScanLines
_RLUSB750
	sta	OAMA+(29*4)+oamsY
	lda	#StatArmorPosY
	cpx	#10
	bcs	_RLUSB760
	lda	#MaxViewScanLines
_RLUSB760
	sta	OAMA+(30*4)+oamsY
;
;	>>>   HERETIC: LIFE GEM ON THE CHAIN   <<<
;
	ldx	(PlayerHealth+RLSNESGSUXVarsO)
	cpx	#100
	bcc	_RLUSB780
	ldx	#100
_RLUSB780
	txa
	sta	WRMPYA
	lda	#%(mul)d
	sta	WRMPYB
	nop
	nop
	nop
	nop
	txa
	clc
	adc	_RDMPYH
	adc	#(RLStatStartPixX+%(x0)d)
	sta	OAMA+(11*4)+oamsX
	adc	#8
	sta	OAMA+(12*4)+oamsX
	adc	#8
	sta	OAMA+(13*4)+oamsX
;
;	>>>   HERETIC: INVENTORY ICON PALETTE + COUNT   <<<
;
	ldx	(PlayerFace+RLSNESGSUXVarsO)	; 'face' cell*2 = (selected item+1)*2
	lda	>_RLInvIconAttr,x
	sta	OAMA+(14*4)+oamsChr+1
	sta	OAMA+(15*4)+oamsChr+1
	sta	OAMA+(16*4)+oamsChr+1
	sta	OAMA+(17*4)+oamsChr+1
	sta	OAMA+(18*4)+oamsChr+1
	sta	OAMA+(19*4)+oamsChr+1
	sta	OAMA+(20*4)+oamsChr+1
	sta	OAMA+(21*4)+oamsChr+1
	sta	OAMA+(22*4)+oamsChr+1
	lda	#MaxViewScanLines
	sta	OAMA+(9*4)+oamsY
	sta	OAMA+(10*4)+oamsY
	ldx	(PlayerInvCount+RLSNESGSUXVarsO)
	cpx	#2				; Count shown from 2 up (as Heretic)
	bcc	_RLUSB800
	lda	#StatInvNumPosY
	sta	OAMA+(10*4)+oamsY
	txa
	cpx	#10
	bcc	_RLUSB790
	sbc	#10				; (carry set)
	pha
	lda	#StatInvNumPosY
	sta	OAMA+(9*4)+oamsY
	lda	#<(InvNumChr+1)
	sta	OAMA+(9*4)+oamsChr
	pla
_RLUSB790
	clc
	adc	#<InvNumChr
	sta	OAMA+(10*4)+oamsChr
_RLUSB800
;
	lda	#(rlfStatus)				; Status Built
""" % dict(mul=GEM_MUL, x0=GEM_X0)

# ---- SNES joypad: Select-combos (rlplayer.a ConvertJOY) --------------------------------------
JOY_OLD = """CJY2000
	lda	JOY1				; JOY1 ORIGINAL
	and	#~(pjFORWARD|pjREVERSE|pjROTATELEFT|pjROTATERIGHT)
	sta	PlayerJoy			; GSU JoyStick Bits
"""
JOY_NEW = """CJY2000
	lda	InvJoyLatch			; Heretic: presses seen by ReadJOY since the
	stz	InvJoyLatch			; last conversion (once per rendered frame)
	ora	JOY1				; JOY1 ORIGINAL
	sta	InvJoyEff
	and	#joySELECT			; Heretic: SELECT held = inventory
	beq	CJY2060
;
;	>>>   SELECT HELD: L/R = PREVIOUS/NEXT ITEM, USE = USE ITEM   <<<
;
	stz	InvVirt
	lda	InvJoyEff
	and	#pjSTRAFELEFT
	beq	CJY2010
	lda	#pjINVPREV
	tsb	InvVirt
CJY2010
	lda	InvJoyEff
	and	#pjSTRAFERIGHT
	beq	CJY2020
	lda	#pjINVNEXT
	tsb	InvVirt
CJY2020
	lda	InvJoyEff
	and	#pjUSE
	beq	CJY2030
	lda	#pjINVUSE
	tsb	InvVirt
CJY2030
	lda	InvVirt
	beq	CJY2040
	sta	InvSelUsed			; A combo was used: no automap on release
	sta	InvVirtLast			; keep it on for 2 conversions (ConvertJOY runs
	lda	#2				; once per rendered frame)
	sta	InvVirtCnt
CJY2040
	lda	#-1
	sta	InvSelHeld
	lda	InvJoyEff
	and	#~(pjFORWARD|pjREVERSE|pjROTATELEFT|pjROTATERIGHT|pjSTRAFELEFT|pjSTRAFERIGHT|pjUSE|pjAUTOMAP)
	ora	InvVirt
	bra	CJY2090
;
;	>>>   SELECT NOT HELD: A TAP WITHOUT A COMBO TOGGLES THE AUTOMAP   <<<
;
CJY2060
	lda	InvSelHeld			; Select just released?
	beq	CJY2070
	stz	InvSelHeld
	lda	InvSelUsed
	stz	InvSelUsed
	bne	CJY2070				; It was a combo
	lda	#2				; AutoMap button for 2 rendered frames
	sta	InvMapPulse
CJY2070
	lda	JOY1
	and	#~(pjFORWARD|pjREVERSE|pjROTATELEFT|pjROTATERIGHT)
	ldx	InvMapPulse
	beq	CJY2090
	cpx	#13				; (guard against an uncleared count)
	bcc	CJY2080
	stz	InvMapPulse
	bra	CJY2090
CJY2080
	dex
	stx	InvMapPulse
	ora	#pjAUTOMAP
CJY2090
	ldx	InvVirtCnt			; Inventory button still to be seen?
	beq	CJY2098
	cpx	#13
	bcs	CJY2096
	dex
	stx	InvVirtCnt
	ora	InvVirtLast
	bra	CJY2098
CJY2096
	stz	InvVirtCnt
CJY2098
	sta	PlayerJoy			; GSU JoyStick Bits
"""

# ---- GSU: inventory use/cycle buttons (rlplayer2.a, alive player) ------------------------------
P2_OLD = """_RLP10000
	move	r9,(<(PlayerJoy+RLGSUSNESXVarsO)) ; Get Joystick Bits
"""
P2_NEW = """_RLP10000
;
;	>>>   HERETIC: INVENTORY (SNES sets pjINV* while SELECT is held)   <<<
;
	move	r9,(<(PlayerJoy+RLGSUSNESXVarsO)) ; Get Joystick Bits
	move	r0,(<PlayerJoyOld)		; Newly pressed bits
	not
	and	r9
	move	r1,#<InvJoyNew
	stw	(r1)
	move	r1,#pjINVNEXT
	and	r1
	beq	_RLPI200
	nop
	ibt	r4,#1
	link	#4
	iwt	r15,#<_RLInvCycle
	nop
_RLPI200
	move	r1,#<InvJoyNew
	ldw	(r1)
	move	r1,#pjINVPREV
	and	r1
	beq	_RLPI300
	nop
	ibt	r4,#-1
	link	#4
	iwt	r15,#<_RLInvCycle
	nop
_RLPI300
	move	r1,#<InvJoyNew
	ldw	(r1)
	move	r1,#pjINVUSE
	and	r1
	beq	_RLPI900
	nop
	link	#4
	iwt	r15,#<_RLInvUse
	nop
_RLPI900
	move	r9,(<(PlayerJoy+RLGSUSNESXVarsO)) ; Get Joystick Bits
"""

P2_ROUTINES = """

;
;	* * * * * * *       HERETIC INVENTORY       * * * * * * *
;
;	InvCounts[NUMINV] (words), InvSel = selected item (-1 = none). Items: 0 Quartz Flask,
;	1 Shadowsphere, 2 Ring of Invincibility, 3 Torch, 4 Tome of Power, 5 Time Bomb.
;
;	>>>   PICKUPS (rlmove7.a _RLItemCode)   <<<
;
_IInvFlask
	ibt	r4,#0
	bra	_IInvAdd
	nop
_IInvShadow
	ibt	r4,#1
	bra	_IInvAdd
	nop
_IInvRing
	ibt	r4,#2
	bra	_IInvAdd
	nop
_IInvTorch
	ibt	r4,#3
_IInvAdd
	move	r1,#<InvCounts			; R1 = &InvCounts[Item]
	from	r4
	to	r0
	add	r4
	with	r1
	add	r0
	ldw	(r1)				; Already carrying the maximum?
	ibt	r2,#%(max)d
	cmp	r2
	blt	_IInvAdd200
	nop
	iwt	r15,#<_RM7XY1000		; Yes!  Leave it there
	nop
_IInvAdd200
	inc	r0
	stw	(r1)
	move	r1,#<InvSel			; Nothing selected?  Select this item
	ldw	(r1)
	moves	r0,r0
	bpl	_IInvAdd300
	nop
	from	r4
	stw	(r1)
_IInvAdd300
	jmp	r11
	nop

;
;	>>>   SELECT NEXT (R4=1) / PREVIOUS (R4=-1) ITEM CARRIED   <<<
;
_RLInvCycle
	move	r1,#<InvSel
	to	r2
	ldw	(r1)
	moves	r2,r2				; Nothing carried?
	bmi	_RLIC900
	nop
	ibt	r3,#%(num)d
_RLIC100
	with	r2
	add	r4
	bpl	_RLIC200
	nop
	ibt	r2,#(%(num)d-1)
_RLIC200
	ibt	r0,#%(num)d
	from	r2
	cmp	r0
	blt	_RLIC300
	nop
	ibt	r2,#0
_RLIC300
	move	r1,#<InvCounts
	from	r2
	to	r0
	add	r2
	with	r1
	add	r0
	ldw	(r1)
	moves	r0,r0
	bne	_RLIC800
	nop
	dec	r3
	bne	_RLIC100
	nop
	ibt	r2,#-1				; Nothing left
_RLIC800
	move	r1,#<InvSel
	from	r2
	stw	(r1)
_RLIC900
	jmp	r11
	nop

;
;	>>>   USE THE SELECTED ITEM   <<<
;
_RLInvUse
	move	r1,#<InvRet			; Save Return Address
	from	r11
	stw	(r1)
	move	r1,#<InvSel
	to	r2
	ldw	(r1)
	moves	r0,r2
	bpl	_RLIU010
	nop
	iwt	r15,#<_RLIU990			; Nothing carried
	nop
_RLIU010
	dec	r0
	bmi	_RLIUFlask
	nop
	dec	r0
	bmi	_RLIUShadow
	nop
	dec	r0
	bmi	_RLIURing
	nop
	dec	r0
	bmi	_RLIUTorch
	nop
	iwt	r15,#<_RLIU990			; Tome/Time Bomb: later
	nop
_RLIUShadow
	move	r0,#%(shadow)d			; #VBlanks
	move	(<InvisibleCount),r0
	bra	_RLIU800
	nop
_RLIURing
	move	r0,#%(ring)d			; #VBlanks
	move	(<InvulnerableCount),r0
	bra	_RLIU800
	nop
_RLIUTorch
	move	r0,#%(torch)d			; #VBlanks
	move	(<LightGoggles),r0
	bra	_RLIU800
	nop
_RLIUFlask
	move	r0,#rloHealth			; Player's Health
	move	r1,(<MPPlayerObject)
	add	r1
	ldw	(r0)
	move	r1,#100				; Full?  Keep the flask (as Heretic)
	sub	r1
	blt	_RLIUF050
	nop
	iwt	r15,#<_RLIU990
	nop
_RLIUF050
	move	r4,#25				; +25, up to 100
	add	r4
	bmi	_RLIUF100
	nop
	with	r4
	sub	r0
_RLIUF100
	link	#4
	iwt	r15,#<_RLAddHealth
	nop
_RLIU800
	move	r1,#<InvSel			; One less
	to	r2
	ldw	(r1)
	move	r1,#<InvCounts
	from	r2
	to	r0
	add	r2
	with	r1
	add	r0
	ldw	(r1)
	dec	r0
	stw	(r1)
	moves	r0,r0
	bne	_RLIU850
	nop
	ibt	r4,#1				; Used the last one: next item carried
	link	#4
	iwt	r15,#<_RLInvCycle
	nop
_RLIU850
	move	r3,#itemup_eff			; Sound
	link	#4
	iwt	r15,#<_RLPlayerSoundEffect
	nop
_RLIU990
	move	r1,#<InvRet			; Return to Caller
	to	r11
	ldw	(r1)
	jmp	r11
	nop
""" % dict(max=INVMAX, num=NUMINV, **DUR)

# ---- GSU: 'face' = selected inventory item (rlstatus.a _RLAnimFace) ---------------------------
ANIMFACE = """_RLAnimFace
	move	r1,#<InvSel			; Heretic: 'face' cell = selected item + 1 (0 = none)
	to	r2
	ldw	(r1)
	inc	r2
	from	r2
	to	r0
	add	r2
	move	(<PlayerFace),r0
	dec	r2				; Count of the selected item
	bpl	_RAF500
	nop
	ibt	r0,#0
	bra	_RAF900
	nop
_RAF500
	move	r1,#<InvCounts
	from	r2
	to	r0
	add	r2
	with	r1
	add	r0
	ldw	(r1)
_RAF900
	move	(<PlayerInvCount),r0
	jmp	r11
	nop


"""


def sub1(t, old, new, what):
    assert t.count(old) == 1, (what, t.count(old))
    return t.replace(old, new)


def patch_statusi(t):
    for k, v in POS.items():
        pat = re.compile(r'(\n%s\t+equ\t+RLStatStartPix([XY]))\+\d+' % k)
        assert len(pat.findall(t)) == 1, k
        t = pat.sub(lambda m: f'{m.group(1)}+{v}', t)
    t = t.rstrip('\n') + '\n;\n;\t>>>   HERETIC INVENTORY   <<<\n;\n'
    for k, v in INV_POS.items():
        t += f'{k}\t\tequ\tRLStatStartPix{k[-1]}+{v}\n'
    t += f'vmINVNUMDEF\t\tequ\t${VM_INVNUMDEF:04x}\t\t; count digit chars (OBJ name table 2)\n'
    t += f'InvNumChr\t\tequ\t(((vmINVNUMDEF&$1fff)>>4)&$ff)\t; first count digit char\n'
    return t


ARMS_OLD = ''.join(
    f'\tdc.w\t((StatArmsPosY+{y:02d})<<8)+(StatArmsPosX+{x:02d}),(%00111100<<8)+<(((vmARMSDEF&$1fff)>>4)+({c:02d}*1))\n'
    for c, (y, x) in enumerate([(0, 0), (0, 8), (0, 16), (0, 24), (8, 0), (8, 8), (8, 16), (8, 24)]))
ARMS_NEW = ''.join(
    f'\tdc.w\t((StatArmsPosY+{y:02d})<<8)+(StatArmsPosX+{x:02d}),(%00111100<<8)+<(((vmARMSDEF&$1fff)>>4)+({c:02d}*1))\n'
    for c, (y, x) in ((0, (0, 0)), (1, (0, 8)), (2, (0, 16)), (4, (8, 0)), (5, (8, 8)), (6, (8, 16)))) + \
    '\tdc.w\t((MaxViewScanLines)<<8)+(StatInvNumPosX+0),(%00111101<<8)+InvNumChr\t; inventory count (tens)\n' \
    '\tdc.w\t((MaxViewScanLines)<<8)+(StatInvNumPosX+5),(%00111101<<8)+InvNumChr\t; inventory count (units)\n'

XFER_OLD = """	dc.w	xftRAM				; Transfer StatNum Def
	dc.4	RLStatNumDef
	dc.4	DeCompBuffer
	dcb.w	3,0
;
	dc.w	xftEnd
"""
XFER_NEW = """	dc.w	xftVRAM16+xftRAW		; Heretic: inventory count digits
	dc.4	RLInvNumDef
	dc.4	vmINVNUMDEF
	dc.w	(10*32)
	dcb.w	2,0
;
""" + XFER_OLD


def patch_statusa(t):
    # Y key on OBJ palette 6 like the others (all key art is quantised to block 14)
    t = sub1(t, '(%00111110<<8)+<(((vmKEYSDEF&$1fff)>>4)+(01*1))',
             '(%00111100<<8)+<(((vmKEYSDEF&$1fff)>>4)+(01*1))', 'keyY pal')
    # ammo icon (ARMS) on OBJ palette 6 (block 14: gold/green/blue)
    n = t.count('(%00110010<<8)+<(((vmARMSDEF')
    assert n == 8, n
    t = t.replace('(%00110010<<8)+<(((vmARMSDEF', '(%00111100<<8)+<(((vmARMSDEF')
    # ammo icon 24x16 (OAMs 3-8); OAMs 9/10 = inventory count digits
    t = sub1(t, ARMS_OLD, ARMS_NEW, 'arms oams')
    # face rows 1-3 = inventory icon in the inventory box (row 0 = life gem)
    for r in (8, 16, 24):
        for c in (0, 8, 16):
            t = sub1(t, f'dc.w\t((StatFacePosY+{r:02d})<<8)+(StatFacePosX+{c:02d})',
                     f'dc.w\t((StatInvPosY+{r - 8:02d})<<8)+(StatInvPosX+{c:02d})', f'face {r},{c}')
    t = sub1(t, XFER_OLD, XFER_NEW, 'xfer')
    # icon palette table read by _RLUpdateStatusBar: must be in RAM code (Super FX owns the ROM bus then)
    t = sub1(t, "\tdc.b\t<(((((vmNUMDEF&$1fff)>>4)+(9*2))+$10)&$1ee)\n",
             "\tdc.b\t<(((((vmNUMDEF&$1fff)>>4)+(9*2))+$10)&$1ee)\n\tinclude\trlinvattr.i\n", 'attr include')
    t = sub1(t, """
;
;	* * * * * * *       TRANSFER LISTS       * * * * * * *
;""", """
	include	rlinvnum.i

;
;	* * * * * * *       TRANSFER LISTS       * * * * * * *
;""", 'inv include')
    i = t.index('\n_RLAnimFace\n') + 1
    j = t.index('\n;\n;\t* * * * * * *       LIST OF ANIMATION FOR INVULNERABLE', i)
    old = t[i:j]
    assert old.count('jmp\tr11') == 2 and '_RAF800' in old, 'AnimFace bounds'
    t = t[:i] + ANIMFACE.rstrip('\n') + '\n' + t[j:]
    # IN digits: 9 px apart
    for name in ('Ammo', 'Health', 'Armor'):
        for old, new in (('+15)', f'+{DIGIT_STEP})'), ('+31)', f'+{2 * DIGIT_STEP})')):
            t = sub1(t, f'<<8)+(Stat{name}PosX{old}', f'<<8)+(Stat{name}PosX{new}', name + old)
    t = sub1(t, '\n;\n\tlda\t#(rlfStatus)\t\t\t\t; Status Built\n', ZEROS, 'zeros')
    return t


def patch_init(t):
    t = sub1(t, """_RLIVM300
	sta	>DeCompBuffer+(RLViewCharY*32*2),x
	inc	a
""", """_RLIVM300
	pha
	ora	>_RLStatTilePal,x			; Heretic: per-tile BG palette
	sta	>DeCompBuffer+(RLViewCharY*32*2),x
	pla
	inc	a
""", 'map loop')
    t = sub1(t, """	sta	VMAINC
	rts


;
;	* * * * * * *       INITIALIZE REALITY_ENGINE VRAM MAPS       * * * * * * *
""", """	sta	VMAINC
	rts

	include	rlstatpal.i


;
;	* * * * * * *       INITIALIZE REALITY_ENGINE VRAM MAPS       * * * * * * *
""", 'table include')
    return t


def patch_irq(t):
    """after a status update the IRQ re-sends only OAMs 23-31 (digits); send 9-31 so the inventory
    count, gem and icon palette change too"""
    return sub1(t, """	lda	#(23*2)				; Transfer OAM structure
	sta	OAMADDL
	lda	#<(OAMA+(23*4))
	sta	DMA6A1L
	lda	#(9*4)				; #Bytes to transfer
""", """	lda	#(9*2)				; Transfer OAM structure (Heretic: count, gem, icon, digits)
	sta	OAMADDL
	lda	#<(OAMA+(9*4))
	sta	DMA6A1L
	lda	#(23*4)				; #Bytes to transfer
""", 'irq oam dma')


def patch_ram7(t):
    t = sub1(t, "PlayerFace\t\tds.w\t1\t\t; Player's Face\n",
             "PlayerFace\t\tds.w\t1\t\t; Player's Face\n"
             "PlayerInvCount\t\tds.w\t1\t\t; Heretic: count of the selected inventory item\n", 'xvars')
    # after the 64-byte patch reserve (XBAND GSU patches, useXBAND=0, run on past it to RAM7C)
    return sub1(t, "PTRAM7B\t\t\tds.b\t64\n\tendif\n",
                "PTRAM7B\t\t\tds.b\t64\n\tendif\n"
                ";\n;\t>>>   HERETIC INVENTORY (RAM7A is full)   <<<\n;\n"
                f"InvCounts\t\tds.w\t{NUMINV}\t\t; #Carried, per item\n"
                "InvSel\t\t\tds.w\t1\t\t; Selected item (-1 = none)\n"
                "InvJoyNew\t\tds.w\t1\t\t; Joystick bits newly pressed\n"
                "InvRet\t\t\tds.w\t1\t\t; _RLInvUse return address\n", 'ram7b')


def patch_ram1(t):
    t = sub1(t, "_PlayerBackPack\t\tds.w\t1\t\t; Player's BackPack\n",
             "_PlayerBackPack\t\tds.w\t1\t\t; Player's BackPack\n"
             f"_PlayerInv\t\tds.w\t{NUMINV}\t\t; Heretic: inventory counts\n"
             "_PlayerInvSel\t\tds.w\t1\t\t; Heretic: selected item (-1 = none)\n", 'player stats')
    return sub1(t, "PlayerJoy0\t\tds.w\t1\t\t; Player's Old JoyStick Bits\n",
                "PlayerJoy0\t\tds.w\t1\t\t; Player's Old JoyStick Bits\n"
                "InvSelHeld\t\tds.w\t1\t\t; Heretic: SELECT was held\n"
                "InvSelUsed\t\tds.w\t1\t\t; Heretic: a SELECT combo was used\n"
                "InvMapPulse\t\tds.w\t1\t\t; Heretic: frames left of AutoMap button\n"
                "InvVirt\t\t\tds.w\t1\t\t; Heretic: virtual inventory buttons\n"
                "InvVirtLast\t\tds.w\t1\t\t; Heretic: last inventory buttons\n"
                "InvVirtCnt\t\tds.w\t1\t\t; Heretic: frames to keep them on\n"
                "InvJoyLatch\t\tds.w\t1\t\t; Heretic: Select/L/R/A seen since last ConvertJOY\n"
                "InvJoyEff\t\tds.w\t1\t\t; Heretic: JOY1 + latch\n", 'joy vars')


def patch_rage(t):
    # WRAM is not cleared at power-on: the Select-tap state must start at 0 (else the automap
    # button can be stuck on and the title screen waits forever for the pad to be released)
    t = sub1(t, "\tjsl\tInitSNES\t\t\t; Initialize SNES\n",
             "\tjsl\tInitSNES\t\t\t; Initialize SNES\n\tmode\t'A!'\n\tlda\t#0\t\t\t\t; Heretic: inventory pad state (long: DBR unknown here)\n"
             + ''.join(f'\tsta\t>{v}\n' for v in ('InvSelHeld', 'InvSelUsed', 'InvMapPulse', 'InvVirt', 'InvVirtLast', 'InvVirtCnt', 'InvJoyLatch')),
             'boot clear')
    t = sub1(t,"\tstz\t_PlayerBackPack\t\t\t; No BackPack\n",
             "\tstz\t_PlayerBackPack\t\t\t; No BackPack\n"
             + ''.join(f'\tstz\t_PlayerInv+{2 * k}\n' for k in range(NUMINV))
             + "\tlda\t#-1\t\t\t\t; Heretic: empty inventory\n\tsta\t_PlayerInvSel\n", 'new game')
    # level end: a jsr only (branches to RAGE9200 jump over this block and are near their limit)
    t = sub1(t, "\tand\t#$00ff\n\tsta\t_PlayerBackPack\n",
             "\tand\t#$00ff\n\tsta\t_PlayerBackPack\n\tjsr\tRAGESaveInv\t\t\t; Heretic: keep the inventory\n",
             'level end')
    return sub1(t, "\tjsl\tCheckSumVars\n\tjmp\tRAGE2000\n",
                "\tjsl\tCheckSumVars\n\tjmp\tRAGE2000\n\n"
                ";\n;\t>>>   HERETIC: SAVE THE INVENTORY AT LEVEL END   <<<\n;\n"
                "\tmode\t'A'\nRAGESaveInv\n"
                + ''.join(f'\tlda\t>InvCounts+{2 * k}\n\tsta\t>_PlayerInv+{2 * k}\n' for k in range(NUMINV))
                + "\tlda\t>InvSel\n\tsta\t>_PlayerInvSel\n\trts\n", 'save inv routine')


def patch_playeri(t):
    return sub1(t, "pjPAUSE\t\t\tequ\tjoySTART\t; PAUSE\n",
                "pjPAUSE\t\t\tequ\tjoySTART\t; PAUSE\n"
                "pjINVUSE\t\tequ\t$0001\t\t; Heretic: SELECT+USE (virtual, set by ConvertJOY)\n"
                "pjINVNEXT\t\tequ\t$0002\t\t; Heretic: SELECT+R\n"
                "pjINVPREV\t\tequ\t$0004\t\t; Heretic: SELECT+L\n", 'pj bits')


def patch_player(t):
    for lab in ('CJY2010', 'CJY2060', 'CJY2080', 'CJY2090', 'CJY2096', 'CJY2098'):
        assert lab not in t, lab
    t = sub1(t, JOY_OLD, JOY_NEW, 'convertjoy')
    t = sub1(t, "\tstx\tJOY1\t\t\t\t; Joystick Controller I\n\tmode\t'A!'\n\trts\n",
             "\tstx\tJOY1\t\t\t\t; Joystick Controller I\n\tmode\t'A!'\n"
             "\ttxa\t\t\t\t\t; Heretic: latch Select/L/R/A presses every VBlank\n"
             "\tand\t#(joySELECT|pjSTRAFELEFT|pjSTRAFERIGHT|pjUSE)\n\ttsb\tInvJoyLatch\n\trts\n", 'joy latch')
    t = sub1(t, "\tlda\t#(18*2)\t\t\t\t; NORMAL Face\n", "\tlda\t#0\t\t\t\t; Heretic: no item\n", 'face')
    return sub1(t, "\tmode\t'a!'\n\tlda\t_PlayerBackPack",
                ''.join(f'\tlda\t>_PlayerInv+{2 * k}\n\tsta\t>InvCounts+{2 * k}\n' for k in range(NUMINV))
                + "\tlda\t>_PlayerInvSel\t\t\t; Heretic: inventory\n\tsta\t>InvSel\n"
                "\tmode\t'a!'\n\tlda\t_PlayerBackPack", 'init inv')


def patch_player2(t):
    for lab in ('_RLPI200', '_RLIC100', '_RLIU800', '_IInvAdd'):
        assert lab not in t, lab
    t = sub1(t, P2_OLD, P2_NEW, 'player2 inv buttons')
    return t.rstrip('\n') + '\n' + P2_ROUTINES


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--fx', required=True)
    ap.add_argument('--fork', required=True)
    a = ap.parse_args()
    for name, fn in (('rlstatus.i', patch_statusi), ('rlstatus.a', patch_statusa), ('rlinit.a', patch_init),
                     ('rlirq.a', patch_irq), ('rlram7.a', patch_ram7), ('rlram1.a', patch_ram1),
                     ('rage.a', patch_rage), ('rlplayer.i', patch_playeri), ('rlplayer.a', patch_player),
                     ('rlplayer2.a', patch_player2)):
        raw = open(os.path.join(a.fork, 'HD', 'source', name), 'rb').read().decode('latin-1')
        crlf = '\r\n' in raw
        t = fn(raw.replace('\r\n', '\n'))
        if crlf:
            t = t.replace('\n', '\r\n')
        dst = os.path.join(a.fx, 'HD', 'source', name)
        open(dst, 'wb').write(t.encode('latin-1'))
        now = time.time()
        os.utime(dst, (now, now))
        print('patched', name)
    for inc in ('rlstatpal.i', 'rlinvnum.i', 'rlinvattr.i'):
        assert os.path.exists(os.path.join(a.fx, 'HD', 'source', inc)), 'run heretic_art.py first (%s)' % inc
    for name in ('rlstatus.a', 'rlinit.a'):          # both include changed .i files
        os.utime(os.path.join(a.fx, 'HD', 'source', name))


if __name__ == '__main__':
    main()
