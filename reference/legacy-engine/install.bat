@echo off
echo Installing NC Pro-Se Litigation Engine...
python -m pip install -r requirements.txt
python -m playwright install chromium
echo.
echo Wiring pre-commit hygiene hook...
git config core.hooksPath scripts
echo.
echo Installation complete. Run run.bat to start the application.
pause
