@echo off
chcp 65001 >nul
setlocal
set "APP_DIR=%~dp0"
if exist "%APP_DIR%DDLWatcher.exe" (
    set "TARGET=%APP_DIR%DDLWatcher.exe"
) else (
    set "TARGET=%APP_DIR%start_ddl_watcher.bat"
)

powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut([Environment]::GetFolderPath('Startup') + '\DDLWatcher.lnk'); $s.TargetPath = '%TARGET%'; $s.WorkingDirectory = '%APP_DIR%'; $s.WindowStyle = 7; $s.Description = '课程 DDL 提醒助手开机自启'; $s.Save()"

if %errorlevel%==0 (
    echo [成功] 已开启开机自启后台运行！
    echo 目标程序：%TARGET%
    echo 如需取消自启，双击同目录下的 disable_autostart.bat 即可。
) else (
    echo [失败] 写入开机启动项失败，请尝试右键选择“以管理员身份运行”。
)
pause
