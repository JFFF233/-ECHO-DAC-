@echo off
chcp 65001 >nul
setlocal
if "%~1"=="" (
    echo 请将一个或多个分轨专辑文件夹直接拖拽到本文件图标上！
    echo.
    python "%~dp0album_to_cue.py"
) else (
    python "%~dp0album_to_cue.py" %*
)
echo.
pause
