@echo off
rem Crea dist\PhotoSuite.exe (file unico)
cd /d "%~dp0"
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "PhotoSuite" --icon "assets\icon.ico" --add-data "assets;assets" ^
  --collect-all pillow_heif --collect-all tkinterdnd2 --collect-data customtkinter ^
  PhotoSuite.py
