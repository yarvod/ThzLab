@echo off
rem Windows build: dist\ThzLab (or dist\<name> with "build.bat <name>")
setlocal

if "%1"=="" (
    set "app_name=ThzLab"
) else (
    set "app_name=%1"
)

set "app_dir=.\dist\%app_name%"

uv sync --locked
if errorlevel 1 exit /b %errorlevel%
rem mermaid.js for the viewer's diagrams (kept once fetched)
uv run python scripts\fetch_web_assets.py
if errorlevel 1 exit /b %errorlevel%
rem ThzLab.exe (the window) and thzlab-cli.exe in one folder
uv run pyinstaller ThzLab.spec -y -- --folder "%app_name%"
if errorlevel 1 exit /b %errorlevel%

rem Updater for in-app updates: standard library only, so a small one-file exe
uv run pyinstaller updater.py -n updater --onefile --noconsole --icon="%cd%\assets\thzlab.ico" -y --distpath .\build\updater_dist --workpath .\build\updater_work --specpath .\build
if errorlevel 1 exit /b %errorlevel%
copy /Y ".\build\updater_dist\updater.exe" "%app_dir%\updater.exe" >nul

endlocal
