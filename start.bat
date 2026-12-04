@echo off
rem Starts ComfyUI (the engine) and Mehfil Studio, then opens http://127.0.0.1:8189 . Run setup.ps1 once first.
cd /d %~dp0
for /f "usebackq tokens=1,* delims==" %%a in (".env") do if not "%%a"=="HF_TOKEN" set "%%a=%%b"
if not defined COMFYUI_DIR set "COMFYUI_DIR=%~dp0ComfyUI"
if not exist "%COMFYUI_DIR%\venv\Scripts\python.exe" (echo ComfyUI not found. Run setup.ps1 first. & pause & exit /b 1)
start "ComfyUI engine" /min "%COMFYUI_DIR%\venv\Scripts\python.exe" "%COMFYUI_DIR%\main.py" --listen 127.0.0.1 --port 8188 --reserve-vram 0.5
echo Waiting for the engine to start (about a minute)...
timeout /t 45 /nobreak >nul
start "" http://127.0.0.1:8189
"%COMFYUI_DIR%\venv\Scripts\python.exe" studio_ui.py
