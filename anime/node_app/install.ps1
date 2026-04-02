# AnimeStream Node.js/Fastify Installation Script
# Run with: powershell -ExecutionPolicy Bypass -File install.ps1

Write-Host ""
Write-Host "========================================"
Write-Host " AnimeStream Node.js/Fastify Setup" -ForegroundColor Cyan
Write-Host "========================================"
Write-Host ""

# Check if Node.js is installed
try {
    $nodeVersion = node --version
    Write-Host "[OK] Node.js $nodeVersion detected" -ForegroundColor Green
} catch {
    Write-Host "[ERROR] Node.js is not installed!" -ForegroundColor Red
    Write-Host "Please download and install Node.js from https://nodejs.org/"
    Write-Host ""
    Read-Host "Press Enter to exit"
    exit 1
}

# Check npm version
try {
    $npmVersion = npm --version
    Write-Host "[OK] npm $npmVersion detected" -ForegroundColor Green
} catch {
    Write-Host "[ERROR] npm is not available!" -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

# Check for package.json
if (-not (Test-Path "package.json")) {
    Write-Host "[ERROR] package.json not found!" -ForegroundColor Red
    Write-Host "Please ensure you're in the node_app directory"
    Read-Host "Press Enter to exit"
    exit 1
}

Write-Host "[OK] package.json found" -ForegroundColor Green

# Create node_modules directory if it doesn't exist
$nodeModulesPath = "node_modules"
if (-not (Test-Path $nodeModulesPath)) {
    Write-Host "[*] Creating node_modules directory..."
    New-Item -ItemType Directory -Path $nodeModulesPath | Out-Null
}

# Install dependencies
Write-Host ""
Write-Host "[*] Installing dependencies... This may take a few minutes..."
Write-Host ""

npm install
if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERROR] npm install failed" -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

Write-Host ""
Write-Host "========================================"
Write-Host " Installation Complete!" -ForegroundColor Green
Write-Host "========================================"
Write-Host ""
Write-Host "To start the server, run:" -ForegroundColor Yellow
Write-Host "  npm start"
Write-Host ""
Write-Host "To start in development mode, run:" -ForegroundColor Yellow
Write-Host "  npm run dev"
Write-Host ""
Write-Host "Then visit: http://localhost:5000"
Write-Host ""
