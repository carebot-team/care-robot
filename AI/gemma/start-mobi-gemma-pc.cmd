@echo off
setlocal
rem Voice test with the PC microphone and speaker. No Orin needed.
if not defined MOBI_WEIGHTS (
    echo Set MOBI_WEIGHTS to the Gemma weight folder first.
    pause
    exit /b 1
)
set "MOBI_AUDIO=pc"
pushd "%~dp0.." || exit /b 1
python -X utf8 -Bu -m gemma voice
set "result=%errorlevel%"
popd
if not "%result%"=="0" pause
exit /b %result%
