@echo off
setlocal DisableDelayedExpansion

rem 아래 세 값은 사용하는 오린과 Windows PC 환경에 맞게 바꾸세요.
rem SSH로 접속할 오린의 IP 주소입니다.
if not defined MOBI_ORIN_HOST set "MOBI_ORIN_HOST=10.10.16.202"
rem 이 PC에서 Kanana를 켜는 실행 파일의 경로입니다.
if not defined MOBI_KANANA set "MOBI_KANANA=%~dp0start-kanana.cmd"
rem 이 PC에서 외부 Whisper STT를 실행할 Python의 경로입니다.
set "MOBI_STT_PYTHON=%LOCALAPPDATA%\MobiStt\venv\Scripts\python.exe"
set "MOBI_STT_SERVER=%~dp0..\..\pc\stt_server.py"

call :server_open 8081 Kanana
if errorlevel 1 (
    if not exist "%MOBI_KANANA%" (
        echo Kanana launcher not found: "%MOBI_KANANA%"
        goto :fail
    )
    start "Mobi Kanana" "%ComSpec%" /d /k ""%MOBI_KANANA%""
)

call :server_open 8082 Whisper
if errorlevel 1 (
    if not exist "%MOBI_STT_PYTHON%" (
        echo Whisper Python not found: "%MOBI_STT_PYTHON%"
        goto :fail
    )
    if not exist "%MOBI_STT_SERVER%" (
        echo Whisper server script not found: "%MOBI_STT_SERVER%"
        goto :fail
    )
    start "Mobi Whisper STT" "%ComSpec%" /d /k ""%MOBI_STT_PYTHON%" "%MOBI_STT_SERVER%""
)

call :port_listening 18090
if not errorlevel 1 (
    echo Port 18090 is already open. If your Mobi tunnel is running, keep using it.
    echo Dashboard: http://127.0.0.1:18090
    pause
    exit /b 0
)

echo Connecting to Orin at %MOBI_ORIN_HOST%...
echo Keep this window open. Dashboard: http://127.0.0.1:18090
ssh.exe -NT -o ExitOnForwardFailure=yes -R 127.0.0.1:18081:127.0.0.1:8081 -R 127.0.0.1:18083:127.0.0.1:8082 -L 127.0.0.1:18090:127.0.0.1:8090 "jetsonorin@%MOBI_ORIN_HOST%"
if errorlevel 1 (
    echo SSH tunnel failed. If port 18081 or 18083 is in use, close the previous STT tunnel and retry.
    goto :fail
)
exit /b 0

:server_open
curl.exe -fsS --max-time 2 "http://127.0.0.1:%~1/health" >nul 2>&1
if not errorlevel 1 (
    echo %~2 is ready on port %~1.
    exit /b 0
)
call :port_listening %~1
if errorlevel 1 exit /b 1
echo Port %~1 is already listening. Check the existing %~2 server window.
exit /b 0

:port_listening
powershell.exe -NoProfile -Command "if (Get-NetTCPConnection -State Listen -LocalPort %~1 -ErrorAction SilentlyContinue) { exit 0 }; exit 1"
exit /b %errorlevel%

:fail
pause
exit /b 1
