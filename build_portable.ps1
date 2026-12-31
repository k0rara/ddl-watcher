$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
Set-Location $PSScriptRoot

$stageDir = "build\_dist_stage"
if (Test-Path $stageDir) {
    Remove-Item -Path $stageDir -Recurse -Force
}

& .\.venv\Scripts\pyinstaller.exe `
    --noconfirm `
    --clean `
    --onedir `
    --windowed `
    --distpath $stageDir `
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
Copy-Item -Path $extraFiles -Destination "$stageDir\DDLWatcher\" -Force

if (-not (Test-Path "dist")) {
    New-Item -ItemType Directory -Path "dist" | Out-Null
}
$zipPath = "dist\DDLWatcher-win64-portable.zip"
if (Test-Path $zipPath) {
    Remove-Item $zipPath -Force
}
& .\.venv\Scripts\python.exe -c "import shutil; shutil.make_archive('dist/DDLWatcher-win64-portable', 'zip', 'build/_dist_stage', 'DDLWatcher')"

$sizeMB = [math]::Round((Get-Item $zipPath).Length / 1MB, 2)
Write-Host "BUILD_OK: $zipPath ($sizeMB MB)"
