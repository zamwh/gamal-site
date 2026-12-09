@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv (python -m venv .venv)
call .venv\Scripts\activate
pip install -q -r requirements.txt
python -c "import pos_release; pos_release.stage_bundle('build/app_code')"
pyinstaller --noconfirm --windowed --additional-hooks-dir build_hooks --name GamalAlmshrqi --icon assets\icon.ico ^
  --add-data "build/app_code;app_code" --add-data "ui;ui" --add-data "site;site" --add-data "assets;assets" --add-data "skills;skills" ^
  --hidden-import pos_update --hidden-import web --hidden-import admin --hidden-import analytics --hidden-import pos_sync ^
  --hidden-import staff_agent --hidden-import telegram_bot --hidden-import devices --hidden-import sync_client launcher.py
echo.
echo البرنامج جاهز في: dist\GamalAlmshrqi\GamalAlmshrqi.exe
pause
