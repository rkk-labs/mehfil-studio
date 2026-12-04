# Mehfil Studio

A clean local web page for making short cinematic AI videos **with sound** on your own PC, using [ComfyUI](https://github.com/comfyanonymous/ComfyUI) and the LTX-2.5 video model. You type a scene, press **Generate**, and the clip appears in a gallery. Everything runs on your machine; nothing is uploaded.

![Mehfil Studio](docs/screenshot.jpg)

## Setup (one time, about 1 hour, mostly downloading ~35-40 GB)
**Easiest:** download **MehfilStudio-Setup.exe** from this repo's *Releases* page and double-click it. It asks for your free Hugging Face token (step 1 below), installs everything into `%LOCALAPPDATA%\MehfilStudio`, and puts a **Mehfil Studio** shortcut on your desktop. Windows may show "Windows protected your PC" because the file is not code-signed: click *More info*, then *Run anyway*.

**Manual setup:**
**You need:** a Windows PC with an **NVIDIA graphics card** (8 GB video memory minimum, 16 GB recommended), 16 GB+ RAM (32 GB recommended), **about 50 GB free disk**, plus [Git](https://git-scm.com/download/win) and [Python 3.12](https://www.python.org) (tick "Add python.exe to PATH").

1. **Free Hugging Face access** (LTX-2.5 is licence-gated):
   - Sign in at https://huggingface.co and accept the licence on https://huggingface.co/Lightricks/LTX-2.5
   - Create a **Read** token at https://huggingface.co/settings/tokens
   - In this folder, make a file named `.env` with one line: `HF_TOKEN=your_token_here` (it is git-ignored; never share it)
2. **Run the setup script** in PowerShell from this folder:
   ```
   powershell -ExecutionPolicy Bypass -File setup.ps1
   ```
   It checks your PC, installs ComfyUI and the LTX nodes, and downloads the right model files for your card (RTX 50-series gets the NVFP4 build, older cards the int8 build). If the download stops, just run it again: it resumes.
3. **Start it:** double-click `start.bat`. It opens **http://127.0.0.1:8189**.

Optional: install [Ollama](https://ollama.com) and any chat model for the ✨ *Enhance my idea* button.

The LTX-2.5 licence requires saying that videos are AI-generated when you share them.

## Tips
- Say the camera first (*close-up, slow push-in, handheld*), then the people, action and light.
- Put spoken lines in quotes and end with `Sound: …`.
- Write *framed from the chest up* to keep hands out of shot.
- A 5-second 9:16 clip takes about 15–20 minutes on an 8 GB laptop GPU.

## Self-test
```
python studio_ui.py --check
```

## Licence
The Mehfil Studio code is MIT licensed (see LICENSE). The LTX-2.5 model files are NOT included and have their own licence from Lightricks.
