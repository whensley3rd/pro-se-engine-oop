@echo off
rem Launch Chrome with the CDP debug port the eCourts scraper attaches to
rem (Settings.cdp_url, default http://127.0.0.1:9222).
rem
rem Uses a dedicated profile directory because (a) recent Chrome ignores
rem --remote-debugging-port on the default profile, and (b) a plain relaunch
rem while normal Chrome is open just opens a tab in the existing session with
rem no debug port. This debug Chrome runs alongside your everyday Chrome.
rem
rem Verify it is listening: open http://127.0.0.1:9222/json/version

set CHROME=C:\Program Files\Google\Chrome\Application\chrome.exe
if not exist "%CHROME%" set CHROME=C:\Program Files (x86)\Google\Chrome\Application\chrome.exe
if not exist "%CHROME%" (
    echo Chrome not found in Program Files. Edit CHROME= in this script.
    exit /b 1
)

start "" "%CHROME%" --remote-debugging-port=9222 --user-data-dir="%LOCALAPPDATA%\pro-se-engine\chrome-debug"
echo Debug Chrome starting. Check http://127.0.0.1:9222/json/version then run the engine.
