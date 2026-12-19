@echo off
setlocal
pushd "%~dp0.." || exit /b 1
python -X utf8 -Bu -m gemma voice %*
set "result=%errorlevel%"
popd
exit /b %result%
