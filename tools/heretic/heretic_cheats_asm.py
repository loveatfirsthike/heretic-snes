"""Engine source patches for the Heretic CHEATS menu (called by heretic_cheats.py --patch-asm).

Idempotent: each insertion is guarded by a marker; originals are backed up once to
build/heretic/asm_backup_cheats/.
"""
import os
import re
import shutil

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
BACKUP = os.path.join(ROOT, 'build', 'heretic', 'asm_backup_cheats')
MARK = 'Heretic cheat'


class Src:
    def __init__(self, fx, name):
        self.path = os.path.join(fx, 'HD', 'source', name)
        raw = open(self.path, 'rb').read().decode('latin-1')
        self.crlf = '\r\n' in raw
        self.t = raw.replace('\r\n', '\n')
        self.name = name
        os.makedirs(BACKUP, exist_ok=True)
        b = os.path.join(BACKUP, name)
        if not os.path.exists(b):
            shutil.copy2(self.path, b)

    def has(self, s):
        return s in self.t

    def after(self, anchor, text, guard):
        """insert text after the (unique) anchor unless guard already present"""
        if guard in self.t:
            return
        assert self.t.count(anchor) == 1, (self.name, anchor)
        self.t = self.t.replace(anchor, anchor + text)

    def before(self, anchor, text, guard):
        if guard in self.t:
            return
        assert self.t.count(anchor) == 1, (self.name, anchor)
        self.t = self.t.replace(anchor, text + anchor)

    def sub(self, old, new):
        if new in self.t:
            return
        assert self.t.count(old) >= 1, (self.name, old)
        self.t = self.t.replace(old, new)

    def save(self):
        t = self.t.replace('\n', '\r\n') if self.crlf else self.t
        open(self.path, 'wb').write(t.encode('latin-1'))


def hdmatm(label, rows, comment):
    """BG2 (menu) visible for the top `rows` tile rows of the menu art (rows <= 14)."""
    s = (f'{label}\n'
         f'\tdc.b\t127\t\t\t\t; BG1+BG2+OBJ at Top ({comment})\n'
         '\tdc.b\t$13\n'
         f'\tdc.b\t(RLVIntTop+(({rows}+4)*8))-127\n'
         '\tdc.b\t$13\n')
    if rows < 14:
        s += (f'\tdc.b\t((RLViewCharY-({rows}+4))*8)\t; BG1+OBJ below Bottom of Menu\n'
              '\tdc.b\t$11\n')
    s += ('\tdc.b\t$01\t\t\t\t; BG1+BG2+OBJ at StatusBar\n'
          '\tdc.b\t$13\n'
          '\tdc.b\t$00\t\t\t\t; END\n')
    return s


def patch(fx, mpatch, names):
    # ---- saved setting + GSU copy ------------------------------------------------------------
    r1 = Src(fx, 'rlram1.a')
    r1.after('_SkillLevel\t\tds.w\t1\t\t; 0=Easy,1=Med,2=Hrd,3=UltVio,4=Ngtmre\n',
             '_CheatGod\t\tds.w\t1\t\t; Heretic cheat: God Mode (-1 = on)\n', '_CheatGod')
    r1.save()
    va = Src(fx, 'vars.a')
    va.after('\tsta\t_MusicOn\n', '\tstz\t_CheatGod\t\t\t; Heretic cheat: God Mode off\n', 'stz\t_CheatGod')
    va.after('\tlda\t_SkillLevel\t\t\t; Player\'s Skill Level\n\tsta\tSkillLevel\n',
             '\tlda\t>_CheatGod\t\t\t; Heretic cheat: God Mode -> GSU\n\tsta\t>CheatGod\n', '>CheatGod')
    va.save()
    r7 = Src(fx, 'rlram7.a')
    r7.after('InvRet\t\t\tds.w\t1\t\t; _RLInvUse return address\n',
             'CheatGod\t\tds.w\t1\t\t; Heretic cheat: God Mode (copy of _CheatGod)\n', 'CheatGod\t')
    r7.save()
    rp = Src(fx, 'rlplayer.a')
    rp.after('\tsta\tLightGoggles\n',
             '\tlda\t>_CheatGod\t\t\t; Heretic cheat: God Mode -> GSU\n\tsta\t>CheatGod\n', '>CheatGod')
    rp.save()
    r2 = Src(fx, 'rlplayer2.a')
    r2.after('_RLDamagePlayer\n',
             '\tmove\tr0,#<CheatGod\t\t\t; Heretic cheat: God Mode (-1)?\n'
             '\tldw\t(r0)\n'
             '\tinc\tr0\n'
             '\tbeq\t_RLDP800\t\t\t; Yes, No Damage!\n'
             '\tnop\n', '#<CheatGod')
    r2.save()

    # ---- menus ---------------------------------------------------------------------------------
    m = Src(fx, 'rlmenus.a')
    # On/Off cells moved below the (now taller) menus: tile rows 12-13
    m.t = m.t.replace('(MenuDeCompBuffer+(09*32*2)', '(MenuDeCompBuffer+(12*32*2)')
    m.t = m.t.replace('(MenuDeCompBuffer+(10*32*2)', '(MenuDeCompBuffer+(13*32*2)')
    # toggle columns (Music/Sounds) from the art
    m.t = re.sub(r'_MusicOn,\(\(5\*32\)\+\d+\)', f"_MusicOn,((5*32)+{mpatch['toggle']['MUSIC: O']})", m.t)
    m.t = re.sub(r'_SoundsOn,\(\(7\*32\)\+\d+\)', f"_SoundsOn,((7*32)+{mpatch['toggle']['SOUNDS: O']})", m.t)
    # main menu: 5th item CHEATS
    i = m.t.index('\n_RLMainMenuData\n') + 1
    j = m.t.index('MenuKeys Terminator', i)
    seg = m.t[i:j].replace('\tdc.b\t4\t\t\t\t\t; #Items', '\tdc.b\t5\t\t\t\t\t; #Items')
    if '_RLMMCCheats' not in seg:
        k = seg.index('_RLMainMenuSoundsData\n')
        k = seg.index('\n', k + len('_RLMainMenuSoundsData\n')) + 1
        seg = seg[:k] + ('\tdc.w\t<(_RLMMCCheats-1)\t\t\t; Heretic cheat: Cheats menu\n'
                         '\tdc.w\t\t0,0,(128<<8)+64\n') + seg[k:]
    m.t = m.t[:i] + seg + m.t[j:]
    assert '\tdc.b\t5\t\t\t\t\t; #Items' in m.t[i:i + 400], 'main menu #items'
    # main menu shows 12 tile rows now
    i = m.t.index('\nRLMainMenuHDMATM\n') + 1
    j = m.t.index('; END\n', i) + len('; END\n')
    m.t = m.t[:i] + hdmatm('RLMainMenuHDMATM', 12, 'MAIN MENU') + m.t[j:]

    # menu data + code (same bank/section as the other menus: before the menu art sections)
    pos = mpatch['level_pos']
    lv_items = ''.join(f'\tdc.w\t<(_RLLMCLevel-1)\t\t\t; {n}\n\tdc.w\t\t0,0,({y + 52}<<8)+{x + 3}\n'
                       for (x, y), n in zip(pos, names))
    god_col = mpatch['toggle']['GOD MODE: O']
    code = f'''
;
;	* * * * * * *       {MARK.upper()}S MENU       * * * * * * *
;
_RLCheatMenuData
	dc.l	RLCheatMenuMap				; Menu VRAM Map
	dc.l	RLCheatMenuDef				; Menu VRAM Def
	dc.l	RLCheatMenuHDMATM			; Menu HDMATM Table
	dc.w	<(_RLCMCInit-1)				; Menu InitCode
	dc.w	<(_RLCMCMainMenu-1)			; Menu BackCode
;
	dc.b	4					; #Items
	dc.w	<(_RLMenuToggle-1)			; God Mode On/Off
_RLCheatMenuGodData
	dc.w		_CheatGod,((3*32)+{god_col}),(78<<8)+43
	dc.w	<(_RLCMCHealth-1)			; Full Health
	dc.w		0,0,(96<<8)+43
	dc.w	<(_RLCMCArms-1)				; All Weapons (+ full ammo)
	dc.w		0,0,(114<<8)+43
	dc.w	<(_RLCMCLevelMenu-1)			; Level Select
	dc.w		0,0,(132<<8)+43
;
	dc.w	0					; MenuKeys Terminator

;
;	* * * * * * *       {MARK.upper()}: LEVEL SELECT MENU       * * * * * * *
;
_RLLevelMenuData
	dc.l	RLLevelMenuMap				; Menu VRAM Map
	dc.l	RLLevelMenuDef				; Menu VRAM Def
	dc.l	RLLevelMenuHDMATM			; Menu HDMATM Table
	dc.w	<(_RLLMCInit-1)				; Menu InitCode
	dc.w	<(_RLLMCBack-1)				; Menu BackCode
;
	dc.b	{len(names)}					; #Items
{lv_items};
	dc.w	(joyLEFT),<(_RLLMCColumn-1)		; Other Column
	dc.w	(joyRIGHT),<(_RLLMCColumn-1)
	dc.w	0					; MenuKeys Terminator

;
;	* * * * * * *       {MARK.upper()}S MENU CODE       * * * * * * *
;
;	>>>   MAIN MENU: CHEATS   <<<
;
	mode	'AX'
_RLMMCCheats
	pla					; Fix Stack
	stz	MenuItem
	lda	#<_RLCheatMenuData		; CHEATS MENU!
	jmp	_RLMenus2
;
;	>>>   INITIALIZE (God Mode On/Off cell)   <<<
;
	mode	'AX'
_RLCMCInit
	ldy	#(_RLCheatMenuGodData-_RLCheatMenuData)
	jmp	_RLMenuToggle2
;
;	>>>   BACK TO MAIN MENU (on CHEATS)   <<<
;
	mode	'AX'
_RLCMCMainMenu
	lda	#4
	sta	MenuItem
	lda	#<_RLMainMenuData		; MAIN MENU!
	jmp	_RLMenus2
;
;	>>>   FULL HEALTH   <<<
;
	mode	'AX'
_RLCMCHealth
	lda	>PlayerDead			; Dead?  Nothing to do
	bne	_RLCMCH800
	lda	#100				; HEALTH 100%
	sta	>(PlayerObject+rloHealth)
	sta	>PlayerHealth
_RLCMCH800
	sec					; EXIT MENUS
	rts
;
;	>>>   ALL WEAPONS + FULL AMMO   <<<
;
	mode	'AX'
_RLCMCArms
	mode	'a!'
	lda	>PlayerArms			; Staff/Wand/Crossbow/Gauntlets/Claw
	ora	#(wtbFist|wtbPistol|wtbShotGun|wtbChainSaw|wtbChainGun)
	sta	>PlayerArms
	mode	'A!'
	lda	>BackPack			; Bag of Holding doubles the maximum
	and	#$00ff
	beq	_RLCMCA200
	lda	#400
	sta	>WeaponBullets
	lda	#100
	sta	>WeaponShells
	sta	>WeaponRockets
	lda	#600
	sta	>WeaponCells
	sec					; EXIT MENUS
	rts
_RLCMCA200
	lda	#200
	sta	>WeaponBullets
	lda	#50
	sta	>WeaponShells
	sta	>WeaponRockets
	lda	#300
	sta	>WeaponCells
	sec					; EXIT MENUS
	rts
;
;	>>>   LEVEL SELECT MENU   <<<
;
	mode	'AX'
_RLCMCLevelMenu
	pla					; Fix Stack
	stz	MenuItem
	lda	#<_RLLevelMenuData		; LEVEL SELECT MENU!
	jmp	_RLMenus2
;
;	>>>   LEVEL SELECT: INITIALIZE (cursor on the current level)   <<<
;
	mode	'AX'
_RLLMCInit
	lda	Level
	cmp	#{len(names)}
	bcc	_RLLMCI200
	lda	#0
_RLLMCI200
	sta	MenuItem
	rts
;
;	>>>   LEVEL SELECT: BACK TO CHEATS (on LEVEL SELECT)   <<<
;
	mode	'AX'
_RLLMCBack
	lda	#3
	sta	MenuItem
	lda	#<_RLCheatMenuData		; CHEATS MENU!
	jmp	_RLMenus2
;
;	>>>   LEVEL SELECT: LEFT/RIGHT = OTHER COLUMN   <<<
;
	mode	'AX'
_RLLMCColumn
	lda	MenuItem
	eor	#{len(names) // 2}
	sta	MenuItem
	clc					; STAY IN MENU
	rts
;
;	>>>   LEVEL SELECT: START LEVEL (new game, current skill)   <<<
;
	mode	'AX'
_RLLMCLevel
	lda	MenuItem			; Level Slot
	xba
	ora	#($4c52&$00ff)			; NEW GAME!
	sta	!(ExitLevel+RLSNESGSUXVarsO)
	sec					; EXIT MENUS
	rts

'''
    anchor = '\n;\n;\t* * * * * * *       MAIN MENU DATA       * * * * * * *\n'
    start = f'\n;\n;\t* * * * * * *       {MARK.upper()}S MENU       * * * * * * *\n'
    if start in m.t:                           # regenerate (cursor table follows the art)
        a, b = m.t.index(start), m.t.index(anchor)
        m.t = m.t[:a] + m.t[b:]
    m.before(anchor, code, '_RLCheatMenuData')
    art = ''
    for name, rows in (('Cheat', 12), ('Level', 14)):
        art += (f'\n;\n;\t* * * * * * *       {MARK.upper()}: {name.upper()} MENU DATA       * * * * * * *\n;\n'
                f'\tSECTION\tRL_{name.upper()}MENU_DATA,RELOC,BASE=$80000000,RORG=$400000\n'
                f'RL{name}MenuMap\n\timage\tRLDATA:COMP/{name}Menu.map0\n'
                f'RL{name}MenuDef\n\timage\tRLDATA:COMP/{name}Menu.def0\n'
                + hdmatm(f'RL{name}MenuHDMATM', rows, f'{name.upper()} MENU'))
    if 'RL_CHEATMENU_DATA' not in m.t:
        m.t = m.t.rstrip('\n') + '\n' + art
    m.save()
    print('patched rlram1.a vars.a rlram7.a rlplayer.a rlplayer2.a rlmenus.a')
