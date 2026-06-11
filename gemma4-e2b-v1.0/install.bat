@echo off
REM ============================================================
REM  Gemma 4 E2B QAT GGUF — Windows Installer
REM  Run from the extracted archive folder
REM ============================================================
setlocal EnableDelayedExpansion

set INSTALL_DIR=%USERPROFILE%\gemma4-e2b-app
if not "%GEMMA4_INSTALL_DIR%"=="" set INSTALL_DIR=%GEMMA4_INSTALL_DIR%

echo.
echo  ============================================================
echo   Gemma 4 E2B QAT GGUF -- Windows Installer
echo  ============================================================
echo.
echo   Install location: %INSTALL_DIR%
echo.

REM ── Check Python ──────────────────────────────────────────────
echo [1/5] Checking Python...
python --version >nul 2>&1
if errorlevel 1 (
    py --version >nul 2>&1
    if errorlevel 1 (
        echo  ERROR: Python not found.
        echo  Install from https://python.org ^(check "Add to PATH"^)
        pause & exit /b 1
    )
    set PYTHON=py
) else (
    set PYTHON=python
)
echo  OK: %PYTHON% found

REM ── Create install dir ────────────────────────────────────────
echo [2/5] Creating install directory...
if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%"
echo  OK: %INSTALL_DIR%

REM ── Copy files ───────────────────────────────────────────────
echo [3/5] Installing files...
set SCRIPT_DIR=%~dp0
set APP_SRC=%SCRIPT_DIR%gemma4-e2b-app
if not exist "%APP_SRC%\server.py" set APP_SRC=%SCRIPT_DIR%
set FILES=server.py ui.html test_server.py requirements.txt README.md gemma4-e2b-tutorial.html
for %%f in (%FILES%) do (
    if exist "%APP_SRC%\%%f" (
        copy /Y "%APP_SRC%\%%f" "%INSTALL_DIR%\%%f" >nul
        echo  Copied: %%f
    ) else (
        echo  WARN: %%f not found, skipped
    )
)
if exist "%APP_SRC%\cli-tester" (
    if exist "%INSTALL_DIR%\cli-tester" rmdir /S /Q "%INSTALL_DIR%\cli-tester"
    xcopy /E /I /Y "%APP_SRC%\cli-tester" "%INSTALL_DIR%\cli-tester" >nul
    echo  Copied: cli-tester
)

REM ── Install Python deps ───────────────────────────────────────
echo [4/5] Installing Python dependencies...
%PYTHON% -m pip install -r "%INSTALL_DIR%\requirements.txt" --quiet
if errorlevel 1 (
    echo  WARN: pip install failed. Try manually:
    echo    pip install fastapi uvicorn httpx python-multipart Pillow pytest pytest-asyncio
) else (
    echo  OK: Dependencies installed
)

REM ── Write start.bat ───────────────────────────────────────────
echo [5/5] Writing launch scripts...
(
echo @echo off
echo cd /d "%%~dp0"
echo echo.
echo echo   Gemma 4 E2B Local Studio
echo echo   Open: http://localhost:8000
echo echo.
echo %PYTHON% server.py
echo pause
) > "%INSTALL_DIR%\start.bat"
echo  Created: start.bat

(
echo @echo off
echo cd /d "%%~dp0"
echo %PYTHON% -m pytest test_server.py -v --tb=short %%*
echo pause
) > "%INSTALL_DIR%\test.bat"
echo  Created: test.bat

echo.
echo  ============================================================
echo   Installation complete!
echo  ============================================================
echo.
echo   Start server : cd %INSTALL_DIR% ^& start.bat
echo   Run tests    : cd %INSTALL_DIR% ^& test.bat
echo.
echo   Model backend (start one first^):
echo     llama-server -hf google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0 --port 8081
echo     ollama run hf.co/google/gemma-4-E2B-it-qat-q4_0-gguf:Q4_0
echo.
pause
