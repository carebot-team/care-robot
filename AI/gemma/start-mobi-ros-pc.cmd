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
rem   MOBI_STT_DEVICE  auto(생략, GPU를 쓸 수 있으면 GPU) / cpu / cuda
rem   MOBI_STT_MODEL   small(생략) / large-v3-turbo. large-v3-turbo는 처음에 1.6GB를 내려받고, GPU 메모리가 모자라면 small로 돌아갑니다

if not defined MOBI_SSH (
    echo Set MOBI_SSH to the SSH alias of your Orin first.
    goto :fail
)
if not defined MOBI_WEIGHTS (
    echo Set MOBI_WEIGHTS to the Gemma weight folder first.
    goto :fail
)
if not defined MOBI_STT_DEVICE set "MOBI_STT_DEVICE=auto"
if not defined MOBI_STT_MODEL set "MOBI_STT_MODEL=small"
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

rem Whisper는 포트를 먼저 열고 모델을 읽은 뒤에 /health에 답한다. 포트만 열린 상태는 준비로 보지 않는다
call :health 8082
if not errorlevel 1 goto :whisper_ready
call :port_listening 8082
if not errorlevel 1 (
    echo Port 8082 is open but Whisper does not answer /health yet. Waiting for it...
    goto :whisper_wait_start
)
if not exist "%MOBI_STT_PYTHON%" (
    echo Whisper Python not found: "%MOBI_STT_PYTHON%"
    goto :fail_pop
)
if not exist "%MOBI_STT_SERVER%" (
    echo Whisper server script not found: "%MOBI_STT_SERVER%"
    goto :fail_pop
)
start "Mobi Whisper STT" "%ComSpec%" /d /k ""%MOBI_STT_PYTHON%" "%MOBI_STT_SERVER%""
echo Starting Whisper %MOBI_STT_MODEL% on 127.0.0.1:8082. Model loading can take a minute.
:whisper_wait_start
set /a tries=0
:whisper_wait
ping -n 3 127.0.0.1 >nul
call :health 8082
if not errorlevel 1 goto :whisper_ready
set /a tries+=1
rem 처음 쓰는 모델은 내려받느라 오래 걸린다
if %tries% geq 300 (
    echo Whisper did not answer /health within about 10 minutes. Check the "Mobi Whisper STT" window.
    goto :fail_pop
)
goto :whisper_wait

:whisper_ready
echo Whisper is ready on port 8082.

call :port_listening 18090
if errorlevel 1 goto :tunnel_start
rem 18090이 열려 있어도 예전 터널이 끊겼거나 다른 프로그램일 수 있어 Orin에서 18081, 18083까지 실제로 확인한다
echo Port 18090 is already open. Checking from the Orin that Gemma and Whisper are reachable...
call :orin_reach
if errorlevel 1 (
    echo The Orin cannot reach Gemma ^(18081^) or Whisper ^(18083^) through the open tunnel.
    echo Close the old tunnel window or the program using port 18090, then run this file again.
    goto :fail_pop
)
echo The existing tunnel works. Dashboard: http://127.0.0.1:18090
popd
pause
exit /b 0

:tunnel_start

echo Connecting to Orin "%MOBI_SSH%"...
echo Keep this window open. Dashboard: http://127.0.0.1:18090
rem Wi-Fi가 끊기면 Orin 쪽 죽은 연결이 몇 분씩 18081, 18083을 잡고 있어 다시 붙지 못한다 (12/31 실제로 겪음). 응답이 없을 때만 터널 연결을 치운다 (fuser는 권한이 없어 찾지 못한다. 터미널과 명령 실행은 이름에 @가 붙어 그대로 둔다)
ssh.exe -o BatchMode=yes -o ConnectTimeout=5 "%MOBI_SSH%" "curl -fs --noproxy '*' -m 4 -o /dev/null http://127.0.0.1:18081/health || pkill -u $(id -un) -xf 'sshd: [a-z0-9_-]+'" >nul 2>&1
rem Wi-Fi가 끊기면 약 15초(5초 x 3회) 뒤 ssh가 끝나게 한다. 없으면 창이 멈춘 채 남는다
ssh.exe -NT -o ExitOnForwardFailure=yes -o ConnectTimeout=5 -o ServerAliveInterval=5 -o ServerAliveCountMax=3 -R 127.0.0.1:18081:127.0.0.1:8081 -R 127.0.0.1:18083:127.0.0.1:8082 -L 127.0.0.1:18090:127.0.0.1:8090 "%MOBI_SSH%"
rem 랜선을 뽑거나 Wi-Fi가 끊겨도 저절로 다시 붙는다 (12/31 자리를 옮기자 터널이 끊겨 모비가 예비 문장만 말함). 끝내려면 창을 닫는다
echo.
echo [%time:~0,8%] Orin connection lost. Reconnecting in 5 seconds... Close this window to stop.
ping -n 6 127.0.0.1 >nul
goto :tunnel_start

:gemma_probe
python -X utf8 -B -m gemma.inference.serve --probe >nul
set "gemma=%errorlevel%"
exit /b 0

:serve_running
powershell.exe -NoProfile -Command "if (Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -match 'gemma\.inference\.serve' -and $_.CommandLine -notmatch '--probe' }) { exit 0 }; exit 1"
exit /b %errorlevel%

:health
curl.exe -fsS --max-time 2 "http://127.0.0.1:%~1/health" >nul 2>&1
exit /b %errorlevel%

:orin_reach
rem Orin의 python3로 터널 너머 /health를 요청한다 (Orin에 curl이 없어도 되게). 프록시는 쓰지 않는다
ssh.exe -o ConnectTimeout=5 "%MOBI_SSH%" "python3 -c 'import urllib.request as u; o = u.build_opener(u.ProxyHandler({})); [o.open(f\"http://127.0.0.1:{p}/health\", timeout=3) for p in (18081, 18083)]'"
exit /b %errorlevel%

:port_listening
powershell.exe -NoProfile -Command "if (Get-NetTCPConnection -State Listen -LocalPort %~1 -ErrorAction SilentlyContinue) { exit 0 }; exit 1"
exit /b %errorlevel%

:fail_pop
popd
:fail
pause
exit /b 1
