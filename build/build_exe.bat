@echo off
REM Run from the project root:  build\build_exe.bat
python -m venv .venv-build || goto :err
call .venv-build\Scripts\activate.bat
pip install -r requirements-build.txt || goto :err
pyinstaller --noconfirm --clean WhatsAppCampaigns.spec || goto :err
echo.
echo Done. Your EXE folder is at dist\WhatsAppCampaigns\WhatsAppCampaigns.exe
exit /b 0
:err
echo Build failed.
exit /b 1
