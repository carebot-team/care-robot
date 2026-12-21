@echo off
setlocal DisableDelayedExpansion

if not "%~1"=="" if /i not "%~1"=="--check" (
    echo Usage: start-kanana.cmd [--check]
    exit /b 2
)

set "RUNTIME=%~dp0..\..\runtime"
set "SERVER=%RUNTIME%\llama-server.exe"
set "MODEL=%~dp0..\..\models\kanana-1.5-8b-q4km.gguf"
set "LORA=%~dp0..\..\models\kanana-8b-care-lora-v9e.gguf"

for %%F in ("%SERVER%" "%MODEL%" "%LORA%") do (
    if not exist "%%~F" (
        echo Missing: %%~F
        echo See README.md for the correct download and file locations.
        exit /b 1
    )
)

pushd "%RUNTIME%" || exit /b 1
if /i "%~1"=="--check" (
    "%SERVER%" --version
    if errorlevel 1 (
        popd
        exit /b 1
    )
    popd
    echo Kanana server, base model and v9e LoRA found.
    exit /b 0
)

"%SERVER%" -m "%MODEL%" --lora "%LORA%" -c 4096 -np 1 -ngl 99 -fa on -ctk q8_0 -ctv q8_0 --cache-ram 0 --jinja --host 127.0.0.1 --port 8081
set "SERVER_STATUS=%ERRORLEVEL%"
popd
exit /b %SERVER_STATUS%
