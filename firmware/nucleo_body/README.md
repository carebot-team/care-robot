# firmware/nucleo_body

Nucleo-F411RE 바디 MCU 펌웨어. MPR121 몸통 터치, MPU-6050 기울기·들어 올림 감지.

> Orin과는 USB 시리얼로 통신합니다. 명령 번호와 데이터 형식은 [docs/serial_protocol.md](../../docs/serial_protocol.md)를 따릅니다.
> 빌드 결과물(.bin, .elf, build 폴더 등)은 git에 넣지 않습니다.

## FreeRTOS 사용

이 펌웨어는 FreeRTOS 위에서 돌린다. 기능만 보면 슈퍼루프로도 되지만, 학습과 취업 준비를 위해 FreeRTOS로 정했다. ESP32(ESP-IDF)도 FreeRTOS 위에서 돌기 때문에 두 펌웨어를 같은 개념(태스크, 큐)으로 설명할 수 있다.

아직 코드는 없다. 아래는 처음 만들 때 따를 설계다.

### CubeMX 설정

- `Middleware > FREERTOS`에서 인터페이스를 **CMSIS_V2**로 켠다.
- `SYS > Timebase Source`를 SysTick에서 **TIM1** 같은 남는 타이머로 바꾼다. FreeRTOS가 SysTick을 쓰기 때문이다. 안 바꾸면 CubeMX가 경고한다.
- 태스크, 큐, 뮤텍스는 아래 표대로 CubeMX의 `Tasks and Queues`, `Mutexes` 탭에서 만든다.

### 태스크

| 태스크 | 우선순위 | 하는 일 |
|---|---|---|
| `TouchTask` | 높음 | MPR121 IRQ 핀(EXTI 인터럽트)이 알려 주면 깨어나서 어느 전극이 눌렸는지 읽는다. 이벤트를 `txQueue`에 넣는다 |
| `ImuTask` | 보통 | `osDelayUntil()`로 일정한 주기(예: 100Hz)마다 MPU-6050을 읽는다. 기울어짐이나 들어 올림을 판단하면 이벤트를 `txQueue`에 넣는다 |
| `SerialTxTask` | 보통 | `txQueue`에서 꺼낸 것을 시리얼 프레임으로 만들어 보낸다. 1초마다 `STATUS`도 이 태스크가 만들어 보낸다(`txQueue`를 기다릴 때 제한 시간을 두고, 1초가 지났으면 STATUS를 먼저 보낸다). 시리얼 송신은 이 태스크만 한다 |
| `SerialRxTask` | 낮음 | UART 수신 링 버퍼에서 바이트를 꺼내 프레임을 맞추고 체크섬을 확인한 뒤 명령을 처리한다. `ACK`와 `HELLO_REPLY`는 직접 UART에 쓰지 않고 `txQueue`에 넣는다 |

### 태스크 사이의 연결

```
TouchTask    ── 터치 이벤트 ──────────┐
ImuTask      ── 몸 사건, IMU 스트림 ──┼──▶ txQueue ──▶ SerialTxTask ──▶ USB 시리얼 ──▶ Orin
SerialRxTask ── ACK, HELLO_REPLY ─────┘                 (1초마다 STATUS도 직접 만듦)

MPR121 IRQ ──(EXTI → 태스크 알림)──▶ TouchTask
(osDelayUntil 주기)               ──▶ ImuTask
Orin ──▶ USB 시리얼 ──(UART RX 인터럽트 → 링 버퍼)──▶ SerialRxTask
```

`txQueue`에 넣는 것: 터치 이벤트, 몸 사건(기울어짐, 들어 올림), IMU 스트림 값, ACK, HELLO_REPLY. 부팅 직후 HELLO_REPLY 한 번도 `txQueue`로 보낸다. 규칙은 [docs/serial_protocol.md](../../docs/serial_protocol.md) 3.3장과 5.1장을 따른다.

### 지킬 것

- **I2C는 `i2cMutex`를 잡고 쓴다.** MPR121과 MPU-6050을 같은 I2C 버스에 달면 두 태스크가 동시에 버스를 쓸 수 있고, 그러면 값이 가끔 깨진다. (버스를 따로 나누면 뮤텍스도 버스마다 둔다.)
- **인터럽트 안에서는 오래 걸리는 일을 하지 않는다.** EXTI 콜백은 `TouchTask`를 깨우기만 하고, I2C 읽기는 태스크에서 한다. UART 수신 인터럽트도 받은 바이트를 링 버퍼에 넣기만 하고, 프레임 파싱은 `SerialRxTask`에서 한다.
- **스택이 넘치는지 확인한다.** 개발 중에는 `configCHECK_FOR_STACK_OVERFLOW`를 켜 둔다.
