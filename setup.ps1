# Mehfil Studio one-time setup for Windows + NVIDIA. Installs ComfyUI, the LTX nodes and the LTX-2.5 model files (~35-40 GB download).
# Run in PowerShell from this folder:   powershell -ExecutionPolicy Bypass -File setup.ps1
# Safe to re-run: finished steps and finished downloads are skipped; a broken download resumes.
# Add -DryRun to only check the PC and print what it would do.
param([string]$Dir = "$PSScriptRoot\ComfyUI", [switch]$DryRun)
$ErrorActionPreference = 'Stop'
function Say($m) { Write-Host "`n== $m" -ForegroundColor Yellow }
function Run($exe, [string[]]$a) { if ($DryRun) { Write-Host "  would run: $exe $($a -join ' ')"; return }; & $exe @a; if ($LASTEXITCODE) { throw "Failed: $exe $($a -join ' ')" } }

Say "Checking this PC"
foreach ($t in 'git', 'python', 'nvidia-smi', 'curl.exe') {
  if (-not (Get-Command $t -ErrorAction SilentlyContinue)) {
    throw @{ git = 'Install Git: https://git-scm.com/download/win'; python = 'Install Python 3.12 from https://www.python.org (tick "Add python.exe to PATH")'
             'nvidia-smi' = 'No NVIDIA driver found. Mehfil Studio needs an NVIDIA graphics card with an up-to-date driver.'; 'curl.exe' = 'curl.exe missing (it ships with Windows 10/11).' }[$t]
  }
}
$gpu = (& nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | Select-Object -First 1).Trim()
Write-Host "  GPU: $gpu"
# NVFP4 weights only run on RTX 50-series (Blackwell); older cards get the int8 build of the same model.
$blackwell = $gpu -match 'RTX\s*50\d\d'
$unet = if ($blackwell) { 'ltx-2.5-22b-distilled-transformer-nvfp4.safetensors' } else { 'ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors' }
Write-Host "  Video model: $unet"
New-Item -ItemType Directory -Force (Split-Path $Dir) | Out-Null
$drive = (Get-Item (Split-Path $Dir)).PSDrive
$freeGB = [int]($drive.Free / 1GB); Write-Host "  Free space on ${drive}: $freeGB GB"
if ($freeGB -lt 50 -and -not (Test-Path "$Dir\models\diffusion_models\$unet")) { throw "Need about 50 GB free on drive $drive (models ~35-40 GB plus Python packages). Only $freeGB GB free." }

# Hugging Face token: LTX-2.5 is licence-gated, so each person uses their own free token.
$envFile = "$PSScriptRoot\.env"
$tok = $env:HF_TOKEN
if (-not $tok -and (Test-Path $envFile)) { $tok = ((Get-Content $envFile) -match '^HF_TOKEN=' | Select-Object -First 1) -replace '^HF_TOKEN=', '' }
if (-not $tok) {
  throw @"
LTX-2.5 needs a free Hugging Face account (one time, about 2 minutes):
  1. Sign in at https://huggingface.co and accept the licence on https://huggingface.co/Lightricks/LTX-2.5
  2. Create a token with 'Read' access at https://huggingface.co/settings/tokens
  3. Make a file named .env next to setup.ps1 containing one line:   HF_TOKEN=your_token_here
  4. Run setup.ps1 again.
"@
}

Say "ComfyUI (the engine)"
if (-not (Test-Path "$Dir\main.py")) { Run git @('clone', '--depth', '1', 'https://github.com/comfyanonymous/ComfyUI.git', $Dir) } else { Write-Host "  already installed" }
$vpy = "$Dir\venv\Scripts\python.exe"
if (-not (Test-Path $vpy)) { Run python @('-m', 'venv', "$Dir\venv") }
Run $vpy @('-m', 'pip', 'install', '--upgrade', 'pip')
Run $vpy @('-m', 'pip', 'install', 'torch', 'torchvision', 'torchaudio', '--index-url', 'https://download.pytorch.org/whl/cu128')
Run $vpy @('-m', 'pip', 'install', '-r', "$Dir\requirements.txt")

Say "LTX video nodes"
$node = "$Dir\custom_nodes\ComfyUI-LTXVideo"
if (-not (Test-Path $node)) { Run git @('clone', '--depth', '1', 'https://github.com/Lightricks/ComfyUI-LTXVideo.git', $node) } else { Write-Host "  already installed" }
Run $vpy @('-m', 'pip', 'install', '-r', "$node\requirements.txt")

Say "Model files (large; resumes if interrupted)"
$base = 'https://huggingface.co/Lightricks/LTX-2.5/resolve/main'
$files = @("diffusion_models/$unet",
           'text_encoders/gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors',
           'vae/ltx-2.5-video-vae-conv-bf16.safetensors',
           'vae/ltx-2.5-audio-vae-bf16.safetensors')
foreach ($f in $files) {
  $dest = Join-Path "$Dir\models" ($f -replace '/', '\')
  if (Test-Path $dest) { Write-Host "  have $f"; continue }
  New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
  Write-Host "  downloading $f"
  # download to .part, rename only when complete, so a half file is never mistaken for a finished one
  Run curl.exe @('-L', '--fail', '-C', '-', '--retry', '5', '-H', "Authorization: Bearer $tok", '-o', "$dest.part", "$base/$f")
  if (-not $DryRun) { Move-Item -Force "$dest.part" $dest }
}

Say "Saving settings"
if (-not $DryRun) {
  $keep = if (Test-Path $envFile) { (Get-Content $envFile) | Where-Object { $_ -notmatch '^(COMFYUI_DIR|LTX_UNET)=' } } else { @() }
  Set-Content -Encoding ascii $envFile ($keep + "COMFYUI_DIR=$Dir" + "LTX_UNET=$unet")
}
Write-Host "`nDone. Start Mehfil Studio with start.bat" -ForegroundColor Green
