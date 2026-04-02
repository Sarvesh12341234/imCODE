@echo off
REM AnimeStream Node.js/Fastify Installation Script

echo.
echo ========================================
echo  AnimeStream Node.js/Fastify Setup
echo ========================================
echo.

REM Check if Node.js is installed
where node >nul 2>nul
if %errorlevel% neq 0 (
    echo [ERROR] Node.js is not installed!
    echo Please download and install Node.js from https://nodejs.org/
    echo.
    pause
    exit /b 1
)

REM Check Node.js version
for /f "tokens=*" %%i in ('node --version') do set NODE_VERSION=%%i
echo [OK] Node.js %NODE_VERSION% detected

REM Check if npm is available
where npm >nul 2>nul
if %errorlevel% neq 0 (
    echo [ERROR] npm is not available!
    pause
    exit /b 1
)

for /f "tokens=*" %%i in ('npm --version') do set NPM_VERSION=%%i
echo [OK] npm %NPM_VERSION% detected

REM Navigate to the node_app directory
echo.
echo [*] Navigating to node_app directory...
cd /d "%~dp0"
if %errorlevel% neq 0 (
    echo [ERROR] Failed to navigate to directory
    pause
    exit /b 1
)

REM Check for package.json
if not exist package.json (
    echo [ERROR] package.json not found!
    echo Please ensure you're in the node_app directory
    pause
    exit /b 1
)

echo [OK] package.json found

REM Install dependencies
echo.
echo [*] Installing dependencies... This may take a few minutes...
echo.
call npm install
if %errorlevel% neq 0 (
    echo [ERROR] npm install failed
    pause
    exit /b 1
)

echo.
echo ========================================
echo  Installation Complete!
echo ========================================
echo.
echo To start the server, run:
echo   npm start
echo.
echo To start in development mode, run:
echo   npm run dev
echo.
pause
