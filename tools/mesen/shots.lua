-- Headless ROM check for Mesen 2 (--testRunner).
-- Env: SHOT_DIR  output folder for PNGs (required)
--      SHOT_PLAN "frame:action,..."  actions: shot | start | a | b | up | down | left | right | md | mu (6-frame menu taps) | fire | quit
-- Default plan walks past logo/title/menus into E1M1 and screenshots along the way.
local dir = os.getenv("SHOT_DIR") or "."
local plan = os.getenv("SHOT_PLAN") or
  "120:shot,400:shot,600:start,700:shot,760:start,820:start,880:start,940:a,1000:a,1060:a,1300:shot,1500:up,1700:shot,1720:quit"

local events = {}
for f, act in string.gmatch(plan, "(%d+):(%a+)") do
  local n = tonumber(f)
  events[n] = events[n] or {}
  table.insert(events[n], act)
end

local frame = 0
local hold = {}      -- action -> frames left to hold
local buttons = { start = "start", a = "a", b = "b", up = "up", down = "down",
                  left = "left", right = "right", fwd = "up", md = "down", mu = "up", fire = "y", select = "select", wpn = "x", l = "l", r = "r" }
-- inventory combos (Heretic): sl = Select+L (previous item), sr = Select+R (next), su = Select+A (use)
local combos = { sl = { "select", "l" }, sr = { "select", "r" }, su = { "select", "a" } }
local current = {}

local function saveShot(tag)
  local png = emu.takeScreenshot()
  local name = string.format("%s/f%05d_%s.png", dir, frame, tag)
  local fh = io.open(name, "wb")
  if fh then fh:write(png); fh:close() end
  emu.log("shot " .. name)
end

-- "spc" action: dump APU RAM (and DSP registers, when exposed) for offline checks.
local function dumpMem(typeName, size, tag)
  local mt = emu.memType[typeName]
  if mt == nil then return end
  local ok, n = pcall(emu.getMemorySize, mt)
  if not ok or n == nil or n == 0 then n = size end
  local t = {}
  for i = 0, n - 1 do t[#t + 1] = string.char(emu.read(i, mt) & 0xFF) end
  local fh = io.open(string.format("%s/f%05d_%s.bin", dir, frame, tag), "wb")
  if fh then fh:write(table.concat(t)); fh:close() end
end

local function saveSpc()
  dumpMem("spcRam", 65536, "spcram")
  dumpMem("spcDspRegisters", 128, "dsp")
  emu.log("spc dump at frame " .. frame)
end

local names = {}
for k, _ in pairs(emu.memType) do names[#names + 1] = k end
emu.log("memTypes: " .. table.concat(names, ","))

-- "tp" action (debug teleport): env TP = "startX,startY,newX,newY,angleDeg". Finds the player RL object
-- in Super FX RAM by its integer X/Y (rloX+2 / rloY+2) and rewrites X, Y, Angle (rloAngle = +14).
local function rd16(mt, a) return emu.read(a, mt) | (emu.read(a + 1, mt) << 8) end
local function wr16(mt, a, v) emu.write(a, v & 0xFF, mt); emu.write(a + 1, (v >> 8) & 0xFF, mt) end
-- TP = "startX,startY;x,y,angle;x,y,angle;..." : each tp action moves to the next target.
local tpAddr, tpIndex = nil, 0
local function teleport()
  local parts = {}
  for s in string.gmatch(os.getenv("TP") or "", "[^;]+") do parts[#parts + 1] = s end
  if #parts < 2 then emu.log("tp: TP env missing"); return end
  local mt = emu.memType.gsuWorkRam or emu.memType.snesGsuWorkRam
  if mt == nil then emu.log("tp: no GSU RAM memType"); return end
  if tpAddr == nil then
    local sx, sy = string.match(parts[1], "(-?%d+),(-?%d+)")
    sx, sy = tonumber(sx) & 0xFFFF, tonumber(sy) & 0xFFFF
    for p = 0, emu.getMemorySize(mt) - 16, 2 do
      if rd16(mt, p + 2) == sx and rd16(mt, p + 6) == sy then tpAddr = p; break end
    end
    if tpAddr == nil then emu.log("tp: player object not found"); return end
  end
  tpIndex = tpIndex + 1
  local t = parts[tpIndex + 1]
  if t == nil then return end
  local nx, ny, ang = string.match(t, "(-?%d+),(-?%d+),(-?%d+)")
  nx, ny, ang = tonumber(nx), tonumber(ny), tonumber(ang)
  wr16(mt, tpAddr + 2, nx & 0xFFFF); wr16(mt, tpAddr + 6, ny & 0xFFFF)
  wr16(mt, tpAddr + 14, math.floor(ang * 65536 / 360) & 0xFFFF)
  emu.log(string.format("tp: player object at $%04X -> %d,%d angle %d", tpAddr, nx, ny, ang))
end

emu.addEventCallback(function()
  frame = frame + 1
  local evs = events[frame]
  if evs then
    for _, act in ipairs(evs) do
      if act == "shot" then saveShot("shot")
      elseif act == "spc" then saveSpc()
      elseif act == "gsuram" then                -- whole Super FX RAM -> fNNNNN_gsuram.bin
        dumpMem(emu.memType.gsuWorkRam and "gsuWorkRam" or "snesGsuWorkRam", 131072, "gsuram")
      elseif act == "wram" then                  -- whole SNES work RAM -> fNNNNN_wram.bin
        dumpMem("snesWorkRam", 131072, "wram")
      elseif act == "wpoke" then                 -- env WPOKE = "addr=val,..." 16-bit writes to SNES work RAM
        for a, v in string.gmatch(os.getenv("WPOKE") or "", "(%x+)=(-?%d+)") do
          local n = tonumber(v) & 0xFFFF
          emu.write(tonumber(a, 16), n & 0xFF, emu.memType.snesWorkRam)
          emu.write(tonumber(a, 16) + 1, n >> 8, emu.memType.snesWorkRam)
        end
      elseif act == "tp" then teleport()
      elseif act == "mons" then                  -- monsters: rloMData (+24) = player's MData + record offset
        local mt = emu.memType.gsuWorkRam or emu.memType.snesGsuWorkRam
        local base = tpAddr and rd16(mt, tpAddr + 24) or tonumber(os.getenv("MDATA") or "18711")
        local names = { [6] = "Soldier", [31] = "Sergeant", [56] = "Trooper", [81] = "Demon",
                        [106] = "CacoDemon", [131] = "LostSoul", [156] = "BaronOfHell" }
        local fh = io.open(dir .. "/mons.txt", "a")
        for p = 0, emu.getMemorySize(mt) - 28, 2 do
          local n = names[rd16(mt, p + 24) - base]
          if n and fh then fh:write(string.format("%d $%04X %s x=%d y=%d health=%d\n", frame, p, n,
            (rd16(mt, p + 2) ~ 0x8000) - 0x8000, (rd16(mt, p + 6) ~ 0x8000) - 0x8000, rd16(mt, p + 26))) end
        end
        if fh then fh:close() end
      elseif act == "monhp" and tpAddr then      -- env MONHP = "offset=health,...": set rloHealth of every
        local mt = emu.memType.gsuWorkRam or emu.memType.snesGsuWorkRam   -- object whose MData = player's + offset
        local base, n = rd16(mt, tpAddr + 24), 0
        for o, h in string.gmatch(os.getenv("MONHP") or "", "(%d+)=(%d+)") do
          for p = tpAddr + 38, tpAddr + 38 * 160, 38 do   -- movable objects: 38-byte records after the player
            local hp = rd16(mt, p + 26)
            if rd16(mt, p + 24) == base + tonumber(o) and hp > 0 and hp < 0x8000 then wr16(mt, p + 26, tonumber(h)); n = n + 1 end
          end
        end
        emu.log("monhp: " .. n .. " objects at frame " .. frame)
      elseif act == "tpmon" and tpAddr then      -- env TPMON = MData offset: stand 80 units east of the first
        local mt = emu.memType.gsuWorkRam or emu.memType.snesGsuWorkRam   -- living such object, facing it (west)
        local want = rd16(mt, tpAddr + 24) + tonumber(os.getenv("TPMON") or "0")
        for p = tpAddr + 38, tpAddr + 38 * 160, 38 do
          local hp = rd16(mt, p + 26)
          if rd16(mt, p + 24) == want and hp > 0 and hp < 0x8000 then
            wr16(mt, tpAddr + 2, (rd16(mt, p + 2) + 80) & 0xFFFF); wr16(mt, tpAddr + 6, rd16(mt, p + 6))
            wr16(mt, tpAddr + 14, 0x8000)
            break
          end
        end
      elseif act == "obj" and tpAddr then        -- player object words (X/Y/Z/angle...) -> obj.txt
        local mt = emu.memType.gsuWorkRam or emu.memType.snesGsuWorkRam
        local w = {}
        for i = 0, 30, 2 do w[#w + 1] = string.format("%d", (rd16(mt, tpAddr + i) ~ 0x8000) - 0x8000) end
        local fh = io.open(dir .. "/obj.txt", "a")
        if fh then fh:write(frame .. ": " .. table.concat(w, " ") .. "\n"); fh:close() end
      elseif act == "poke" then                  -- env POKE = "addr=val,..." 16-bit writes to Super FX RAM (hex addr)
        local mt = emu.memType.gsuWorkRam or emu.memType.snesGsuWorkRam
        for a, v in string.gmatch(os.getenv("POKE") or "", "(%x+)=(-?%d+)") do wr16(mt, tonumber(a, 16), tonumber(v)) end
        emu.log("poke at frame " .. frame)
      elseif act == "pz" and tpAddr then         -- env PZ = "z,floor,ceiling": player Z (+8) and the
        local mt = emu.memType.gsuWorkRam or emu.memType.snesGsuWorkRam   -- floor/ceiling (+28/+30) after a tp
        local z, fl, ce = string.match(os.getenv("PZ") or "", "(-?%d+),(-?%d+),(-?%d+)")
        wr16(mt, tpAddr + 8, tonumber(z) & 0xFFFF); wr16(mt, tpAddr + 28, tonumber(fl) & 0xFFFF)
        wr16(mt, tpAddr + 30, tonumber(ce) & 0xFFFF)
      elseif act == "hp" and tpAddr then         -- env HP: player health (rloHealth = +26)
        wr16(emu.memType.gsuWorkRam or emu.memType.snesGsuWorkRam, tpAddr + 26, tonumber(os.getenv("HP") or "40"))
      elseif act == "ram" then                   -- env RAM = "addr,..." (hex): 16-bit Super FX RAM words -> ram.txt
        local mt = emu.memType.gsuWorkRam or emu.memType.snesGsuWorkRam
        local w = {}
        for a in string.gmatch(os.getenv("RAM") or "", "%x+") do
          w[#w + 1] = string.format("%s=%d", a, (rd16(mt, tonumber(a, 16)) ~ 0x8000) - 0x8000)
        end
        if tpAddr then w[#w + 1] = "hp=" .. rd16(mt, tpAddr + 26) end
        local fh = io.open(dir .. "/ram.txt", "a")
        if fh then fh:write(frame .. ": " .. table.concat(w, " ") .. "\n"); fh:close() end
      elseif act == "oam" then                   -- first 32 OAM entries (+ high table) -> oam.txt
        local mt = emu.memType.snesSpriteRam
        local fh = io.open(dir .. "/oam.txt", "a")
        if fh then
          fh:write("frame " .. frame .. "\n")
          for i = 0, 31 do
            fh:write(string.format("%2d x=%3d y=%3d chr=%02X attr=%02X\n", i, emu.read(i * 4, mt),
              emu.read(i * 4 + 1, mt), emu.read(i * 4 + 2, mt), emu.read(i * 4 + 3, mt)))
          end
          local hi = {}
          for i = 0, 7 do hi[#hi + 1] = string.format("%02X", emu.read(512 + i, mt)) end
          fh:write("hi " .. table.concat(hi, " ") .. "\n")
          local cpu = emu.memType.snesMemory or emu.memType.cpu
          for a in string.gmatch(os.getenv("CPUDUMP") or "", "%x+") do   -- env CPUDUMP = "hexaddr,..." 8 bytes each
            local b = {}
            for k = 0, 7 do b[#b + 1] = string.format("%02X", emu.read(tonumber(a, 16) + k, cpu)) end
            fh:write(a .. ": " .. table.concat(b, " ") .. "\n")
          end
          fh:close()
        end
      elseif combos[act] then
        for _, b in ipairs(combos[act]) do hold[b] = tonumber(os.getenv("COMBOHOLD") or "8") end
      elseif act == "quit" then saveShot("final"); emu.stop(0)
      elseif buttons[act] then
        hold[act] = ((act == "up" or act == "down") and 120) or ((act == "left" or act == "right" or act == "fwd") and 20) or 6
      end
    end
  end
  current = {}
  for act, left in pairs(hold) do
    if left > 0 then current[buttons[act]] = true; hold[act] = left - 1 end
  end
end, emu.eventType.startFrame)

-- env APULOG = "fromFrame,toFrame": log CPU writes to the APU ports ($2140-$2143) -> apu.txt
-- (sound effect requests show up here; used to check which sounds a weapon triggers).
local apuFrom, apuTo = string.match(os.getenv("APULOG") or "", "(%d+),(%d+)")
if apuFrom then
  apuFrom, apuTo = tonumber(apuFrom), tonumber(apuTo)
  local fh = io.open(dir .. "/apu.txt", "w")
  local function onApu(address, value)
    if fh and frame >= apuFrom and frame <= apuTo then
      fh:write(string.format("%d %06X %02X\n", frame, address, value)); fh:flush()
    end
  end
  for bank = 0, 0xFF do           -- the ports are mirrored in banks $00-$3F and $80-$BF
    if bank < 0x40 or (bank >= 0x80 and bank < 0xC0) then
      local a = bank * 0x10000 + 0x2140
      emu.addMemoryCallback(onApu, emu.callbackType.write, a, a + 3, emu.cpuType.snes, emu.memType.snesMemory)
    end
  end
end

-- Input must be injected when the game polls the pad, or the real
-- (empty) controller state overwrites it during gameplay.
emu.addEventCallback(function()
  emu.setInput(current, 0)
end, emu.eventType.inputPolled)
