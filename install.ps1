# Mehfil Studio installer (run by MehfilStudio-Setup.exe, or directly). Installs to %LOCALAPPDATA%\MehfilStudio (no admin needed),
# asks once for the person's own free Hugging Face token, runs setup.ps1, and adds a desktop shortcut.
$ErrorActionPreference = 'Stop'
$Host.UI.RawUI.WindowTitle = 'Mehfil Studio setup'
$target = Join-Path $env:LOCALAPPDATA 'MehfilStudio'
try {
  Write-Host "`nMehfil Studio setup" -ForegroundColor Magenta
  Write-Host "Installs to: $target`nNeeds: NVIDIA graphics card, Git, Python 3.12, ~50 GB free disk, and about an hour (mostly downloading).`n"

  New-Item -ItemType Directory -Force $target | Out-Null
  foreach ($f in 'studio_ui.py', 'ltx_run.py', 'setup.ps1', 'start.bat', 'README.md') { Copy-Item -Force (Join-Path $PSScriptRoot $f) $target }

  $envFile = Join-Path $target '.env'
  $hasTok = (Test-Path $envFile) -and ((Get-Content $envFile) -match '^HF_TOKEN=.+')
  if (-not $hasTok) {
    Write-Host "The LTX-2.5 video model needs a FREE Hugging Face token (one time):" -ForegroundColor Yellow
    Write-Host "  1. Sign in and press 'Agree' on the licence page (opening it now)."
    Write-Host "  2. Create a token with 'Read' access on the tokens page (opening it now)."
    Write-Host "  3. Paste the token below (it stays on this PC only).`n"
    Start-Process 'https://huggingface.co/Lightricks/LTX-2.5'
    Start-Process 'https://huggingface.co/settings/tokens'
    $sec = Read-Host 'Paste your Hugging Face token and press Enter' -AsSecureString
    $tok = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)).Trim()
    if (-not $tok) { throw 'No token entered. Run the installer again when you have one.' }
    $keep = if (Test-Path $envFile) { (Get-Content $envFile) | Where-Object { $_ -notmatch '^HF_TOKEN=' } } else { @() }
    Set-Content -Encoding ascii $envFile ($keep + "HF_TOKEN=$tok")
  }

  & (Join-Path $target 'setup.ps1') -Dir (Join-Path $target 'ComfyUI')

  $lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Mehfil Studio.lnk'
  $s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
  $s.TargetPath = Join-Path $target 'start.bat'; $s.WorkingDirectory = $target; $s.Description = 'Start Mehfil Studio'; $s.Save()
  Write-Host "`nAll set. Double-click 'Mehfil Studio' on your desktop to start." -ForegroundColor Green
} catch {
  Write-Host "`nSetup stopped: $($_.Exception.Message)" -ForegroundColor Red
  Write-Host "Fix the problem above and run the installer again; finished steps are skipped."
}
Read-Host "`nPress Enter to close"
