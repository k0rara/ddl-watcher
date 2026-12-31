@echo off
chcp 65001 >nul
set "LNK=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\DDLWatcher.lnk"
if exist "%LNK%" (
    del /f /q "%LNK%"
    echo [成功] 已关闭课程 DDL 提醒助手的开机自启。
) else (
    echo [提示] 当前未检测到开机自启快捷方式。
)
pause
