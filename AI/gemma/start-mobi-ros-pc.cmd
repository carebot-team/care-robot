@echo off
setlocal DisableDelayedExpansion

rem 모비 ROS 2 실행용 PC 준비: Gemma 서버(8081), Whisper STT(8082), Orin SSH 터널을 한 번에 연결합니다.
rem   Orin 18081 -> PC 8081 (Gemma: 장면 판단 + 대화)
rem   Orin 18083 -> PC 8082 (Whisper STT)
rem   PC 18090 -> Orin 8090 (대시보드)
rem 모든 포트는 127.0.0.1에만 엽니다. Gemma 모델, 해시, LoRA 확인은 inference/server.py와 같습니다.
rem 필요한 값 (IP나 키는 이 파일에 넣지 마세요):
rem   MOBI_SSH      호스트 키를 미리 확인한 Orin SSH 별칭
rem   MOBI_WEIGHTS  Gemma 가중치 폴더 (configs/weights.json의 세 파일)
rem   MOBI_SERVER   llama-server.exe 경로 (PATH에 있으면 생략)
rem   MOBI_STT_PYTHON  Whisper를 실행할 Python (생략하면 %LOCALAPPDATA%\MobiStt\venv\Scripts\python.exe)

if not defined MOBI_SSH (
    echo Set MOBI_SSH to the SSH alias of your Orin first.
    goto :fail
)
if not defined MOBI_WEIGHTS (
    echo Set MOBI_WEIGHTS to the Gemma weight folder first.
    goto :fail
)
if not defined MOBI_STT_PYTHON set "MOBI_STT_PYTHON=%LOCALAPPDATA%\MobiStt\venv\Scripts\python.exe"
set "MOBI_STT_SERVER=%~dp0..\pc\stt_server.py"
pushd "%~dp0.." || goto :fail

call :gemma_probe
if "%gemma%"=="10" (
    start "Mobi Gemma" "%ComSpec%" /d /k "python -X utf8 -B -m gemma.inference.serve"
    echo Starting Gemma on 127.0.0.1:8081. Weight check and loading can take a few minutes.
)
set /a tries=0
:gemma_wait
if "%gemma%"=="0" goto :gemma_ready
if "%gemma%"=="11" (
    echo Port 8081 is used by a server that is not this Gemma model and LoRA. Close it and retry.
    goto :fail_pop
)
if not "%gemma%"=="10" if not "%gemma%"=="12" (
    echo Gemma check failed with code %gemma%. Check Python and MOBI_WEIGHTS.
    goto :fail_pop
)
set /a tries+=1
rem 창의 Gemma 서버가 해시 불일치 등으로 바로 끝났으면 5분을 기다리지 않고 알린다
if "%gemma%"=="10" if %tries% geq 3 (
    call :serve_running
    if errorlevel 1 (
        echo Gemma server stopped before it was ready. Read the error in the "Mobi Gemma" window.
        goto :fail_pop
    )
)
if %tries% geq 100 (
    echo Gemma was not ready within about 5 minutes. Check the "Mobi Gemma" window.
    goto :fail_pop
)
ping -n 4 127.0.0.1 >nul
call :gemma_probe
goto :gemma_wait

:gemma_ready
echo Gemma is ready on port 8081.

call :server_open 8082 Whisper
if errorlevel 1 (
    if not exist "%MOBI_STT_PYTHON%" (
        echo Whisper Python not found: "%MOBI_STT_PYTHON%"
        goto :fail_pop
    )
    if not exist "%MOBI_STT_SERVER%" (
        echo Whisper server script not found: "%MOBI_STT_SERVER%"
        goto :fail_pop
    )
    start "Mobi Whisper STT" "%ComSpec%" /d /k ""%MOBI_STT_PYTHON%" "%MOBI_STT_SERVER%""
)

call :port_listening 18090
if not errorlevel 1 (
    echo Port 18090 is already open. If your Mobi tunnel is running, keep using it.
    echo Dashboard: http://127.0.0.1:18090
    popd
    pause
    exit /b 0
)

echo Connecting to Orin "%MOBI_SSH%"...
echo Keep this window open. Dashboard: http://127.0.0.1:18090
ssh.exe -NT -o ExitOnForwardFailure=yes -R 127.0.0.1:18081:127.0.0.1:8081 -R 127.0.0.1:18083:127.0.0.1:8082 -L 127.0.0.1:18090:127.0.0.1:8090 "%MOBI_SSH%"
if errorlevel 1 (
    echo SSH tunnel failed. If port 18081 or 18083 is in use on the Orin, close the previous tunnel and retry.
    goto :fail_pop
)
popd
exit /b 0

:gemma_probe
python -X utf8 -B -m gemma.inference.serve --probe >nul
set "gemma=%errorlevel%"
exit /b 0

:serve_running
powershell.exe -NoProfile -Command "if (Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -match 'gemma\.inference\.serve' -and $_.CommandLine -notmatch '--probe' }) { exit 0 }; exit 1"
exit /b %errorlevel%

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

:fail_pop
popd
:fail
pause
exit /b 1
