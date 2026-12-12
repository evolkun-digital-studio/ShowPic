$ErrorActionPreference = "Stop"

Write-Host "Starting Metadata Cleaner (Images, Audio, Video) Setup..." -ForegroundColor Cyan

# 1. Check Python
if (!(Get-Command "python" -ErrorAction SilentlyContinue)) {
    Write-Host "Python is not installed or not in PATH. Please install Python 3.8+ first." -ForegroundColor Red
    Exit 1
}

# 2. Check ExifTool
if (!(Get-Command "exiftool" -ErrorAction SilentlyContinue)) {
    Write-Host "ExifTool is not installed or not in PATH." -ForegroundColor Yellow
    Write-Host "Attempting to install ExifTool via winget..." -ForegroundColor Cyan
    try {
        winget install OliverBetz.ExifTool --accept-package-agreements --accept-source-agreements
        # Refresh environment variables in the current session
        $env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")
    } catch {
        Write-Host "Failed to install ExifTool automatically. Please install it manually from https://exiftool.org/ and add it to your PATH." -ForegroundColor Red
        Write-Host "Press any key to exit..."
        $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown") | Out-Null
        Exit 1
    }
}

# 2b. Check FFmpeg (needed for audio & video files)
if (!(Get-Command "ffmpeg" -ErrorAction SilentlyContinue)) {
    Write-Host "FFmpeg is not installed or not in PATH." -ForegroundColor Yellow
    Write-Host "Attempting to install FFmpeg via winget..." -ForegroundColor Cyan
    try {
        winget install Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
        $env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")
    } catch {
        Write-Host "Failed to install FFmpeg automatically. Images will still work; for audio/video install it from https://ffmpeg.org/ and add it to your PATH." -ForegroundColor Yellow
    }
}

# 3. Setup Virtual Environment
$VenvDir = "venv"
if (!(Test-Path $VenvDir)) {
    Write-Host "Creating Python virtual environment..." -ForegroundColor Cyan
    python -m venv $VenvDir
}

# 4. Activate Venv & Install Requirements
Write-Host "Activating virtual environment and installing dependencies..." -ForegroundColor Cyan
$ActivateScript = ".\$VenvDir\Scripts\Activate.ps1"
if (Test-Path $ActivateScript) {
    . $ActivateScript
    python -m pip install --upgrade pip | Out-Null
    pip install -r requirements.txt
} else {
    Write-Host "Failed to find virtual environment activation script." -ForegroundColor Red
    Exit 1
}

# 5. Start Application
Write-Host "Starting Flask application..." -ForegroundColor Green
$AppJob = Start-Process -FilePath "python" -ArgumentList "app.py" -PassThru -NoNewWindow

# Wait a moment for server to start
Start-Sleep -Seconds 2

# 6. Open Browser
Write-Host "Opening web interface in your default browser..." -ForegroundColor Cyan
Start-Process "http://127.0.0.1:5000"

Write-Host "Application is running! Press Ctrl+C to stop the server." -ForegroundColor Yellow
Wait-Process -Id $AppJob.Id
