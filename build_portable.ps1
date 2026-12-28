$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
Set-Location $PSScriptRoot

& .\.venv\Scripts\pyinstaller.exe `
    --noconfirm `
    --clean `
    --onedir `
    --windowed `
    --name DDLWatcher `
    --collect-all playwright `
    --collect-all winotify `
    --collect-data tzdata `
    --collect-submodules apscheduler `
    --hidden-import pystray._win32 `
    run_app.py

$extraFiles = @(
    "README.md",
    "LICENSE",
    "enable_autostart.bat",
    "disable_autostart.bat",
    "Dockerfile",
    "docker-compose.yml",
    "deploy_server.sh",
    "requirements-server.txt"
)
Copy-Item -Path $extraFiles -Destination "dist\DDLWatcher\" -Force

if (Test-Path "dist\DDLWatcher\data") {
    Remove-Item -Path "dist\DDLWatcher\data" -Recurse -Force
}

$zipPath = "dist\DDLWatcher-win64-portable.zip"
if (Test-Path $zipPath) {
    Remove-Item $zipPath -Force
}
& .\.venv\Scripts\python.exe -c "import shutil; shutil.make_archive('dist/DDLWatcher-win64-portable', 'zip', 'dist', 'DDLWatcher')"

$sizeMB = [math]::Round((Get-Item $zipPath).Length / 1MB, 2)
Write-Host "BUILD_OK: $zipPath ($sizeMB MB)"
