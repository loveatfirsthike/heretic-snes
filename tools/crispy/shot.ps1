# Boot Crispy Heretic windowed (test configs in this folder), wait, capture the window, close it.
# Usage: powershell -File tools\crispy\shot.ps1 -Out shot.png [-Pwad part.wad] [-Warp "1 4"] [-Wait 6] [-Extra "-nomonsters"]
param([string]$Out, [string]$Pwad = "", [string]$Warp = "1 1", [int]$Wait = 6, [string]$Extra = "")
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$exe = Join-Path $root 'DoomSNESTool\DoomSNESTools-V0_01-Windows-x64-Public-20261026\crispy-heretic-7.2.0-win64\crispy-heretic.exe'
$args_ = @('-iwad', "`"$root\HERETIC\HERETIC1.WAD`"", '-config', "`"$PSScriptRoot\heretic-test.cfg`"",
           '-extraconfig', "`"$PSScriptRoot\crispy-test.cfg`"", '-nosound', '-nograbmouse', '-skill', '3', '-warp') + ($Warp -split ' ')
if ($Pwad) { $args_ += @('-file', "`"$Pwad`"") }
if ($Extra) { $args_ += ($Extra -split ' ') }
# Launch like a terminal does (CreateProcess, no shell-execute): output is redirected to a log.
$p = Start-Process -FilePath $exe -ArgumentList $args_ -PassThru -WorkingDirectory $PSScriptRoot `
     -RedirectStandardOutput "$PSScriptRoot\crispy-stdout.log" -RedirectStandardError "$PSScriptRoot\crispy-stderr.log"
Start-Sleep $Wait
Add-Type -AssemblyName System.Drawing
if (-not ('CW2' -as [type])) {
Add-Type @'
using System; using System.Runtime.InteropServices;
public class CW2 { [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out R r);
[DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr dc, uint f);
public struct R { public int L, T, Rr, B; } }
'@ }
$p.Refresh()
if ($p.HasExited) { "crispy exited early (code $($p.ExitCode))"; exit 1 }
$h = $p.MainWindowHandle
$r = New-Object CW2+R; [CW2]::GetWindowRect($h, [ref]$r) | Out-Null
$bmp = New-Object Drawing.Bitmap ($r.Rr - $r.L), ($r.B - $r.T)
# Render only Crispy's own window (PW_RENDERFULLCONTENT), never the screen: windows on top don't matter.
$g = [Drawing.Graphics]::FromImage($bmp); $dc = $g.GetHdc(); [CW2]::PrintWindow($h, $dc, 2) | Out-Null; $g.ReleaseHdc($dc); $g.Dispose()
$bmp.Save($Out)
Stop-Process -Id $p.Id
"saved $Out"
