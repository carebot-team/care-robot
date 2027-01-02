# 모비 낙상 대응 ROS 2 워크스페이스

[팀 아키텍처 v0.5](../../../docs/architecture.md) 4장의 시연을 ROS 2 Jazzy 패키지로 구성했습니다. 공용 메시지는 `care_interfaces`(토픽 약속 v1)를 쓰며, 낙상 응답에 필요한 `fall_*` 행동과 `action_id`를 추가했습니다. 빌드·실행 스크립트는 `ros2_ws/`에 있습니다.

## WSL에서 Gazebo로 실행

기존 Gazebo를 실행한 터미널에서 Ctrl+C로 종료한 후 아래를 실행합니다. 첫 실행은 빌드까지 합니다. 의존성이 없으면 설치 항목을 표시합니다.

```bash
cd <care-robot 저장소>/ros2_ws
bash run-sim.sh
```

준비가 끝나면 와플 카메라가 사람 모형을 2초 관찰합니다. 사람이 쓰러지고 LED가 켜지면 와플이 상자를 피해 사람 앞 약 0.9m까지 이동하는 흐름을 확인합니다. 도착이 확인되면 터미널에 `모비: 괜찮으세요?`가 표시되고, 음성 재생이 끝나고 2초 뒤에 LED가 꺼집니다. 한국어 음성은 `espeak-ng` 또는 Windows에 설치된 한국어 음성을 사용합니다. 직접 준비한 음성은 `wav_file:=/경로/안부.wav`로 지정할 수 있습니다.

```bash
bash run-sim.sh scenario:=blocked
```

이 경우에는 집 전체를 가로지르는 벽이 추가됩니다. 접근에 실패하면 LED가 켜진 채로 남고, 도착 후 대사 없이 `[모의] 가족 알림 발생`이 표시됩니다. 실행 설정은 `gui:=false`와 `rviz:=false`도 지원합니다.

### 가족 알림 모의 테스트

가제보를 실행할 때 대상자의 응답을 고릅니다. 가족 알림은 터미널 로그로만 시험합니다.

| 실행 옵션 | 모의 응답 | 예상 로그 |
| --- | --- | --- |
| `reply:=ok` | 괜찮아요 | `[모의] 대상자: 괜찮아요 · 가족 알림 없음` |
| `reply:=help` (기본값) | 도와주세요 | `[모의] 가족 알림 발생` |
| `reply:=silent` | 무응답 | `[모의] 가족 알림 발생` |

예를 들어 `bash run-sim.sh reply:=silent`로 실행합니다. 도착하면 안부 음성이 끝나고 2초 뒤 결과가 표시됩니다. 통로 차단에서는 선택한 응답과 관계없이 사람에게 질문할 수 없었던 경우로 처리합니다.

### ROS 2 메시지를 확인하려면

시뮬레이션을 실행한 상태에서 WSL의 두 번째 터미널에 아래를 붙여넣습니다. `topic echo`는 메시지가 전달될 때마다 내용을 보여줍니다. 시뮬레이션은 기본 ROS 도메인 번호 63을 사용합니다.

```bash
source /opt/ros/jazzy/setup.bash
source ~/mobi_fall_ros2_build/install/local_setup.bash
export ROS_DOMAIN_ID=63 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
ros2 topic echo /navigation/result
```

## 코드 역할

| ROS 2 패키지 | 연결과 역할 |
| --- | --- |
| `care_interfaces` | 팀 공용 메시지. `RobotAction`과 `NavigationResult`는 `uint32 action_id`로 짝을 맞추고, 위치의 시각과 좌표계는 `target_point.header`를 사용합니다. |
| `care_perception` | `people_tracker`는 D435 영상에서 등록 얼굴·표정·위치를 읽고 PC의 Gemma 4 E4B로 장면(표정·동작)을 판단해 `/perception/people`(5Hz)에 보냅니다. Gazebo는 모형에 맞춰 모의 `FallEvent`를 보냅니다. Orin은 D435 컬러와 정렬된 Depth를 기존 `FallPoseProcessor`에 연결하고, 낙상 의심 상태에서 시간상 가까운 3D 하강 근거가 있으면 `confirmed`를 보냅니다. |
| `care_emotion` | `/perception/fall`의 `confirmed`에서 걱정 표정과 `approach`를 보냅니다. 같은 번호의 `/navigation/result`가 `succeeded`면 `check_on`을 보냅니다. 실물에서는 안부 뒤 `/interaction/heard`를 보고 괜찮음이면 표정을 되돌리고, 도움 요청·무응답이면 걱정 표정을 유지하며 `[모의] 가족 알림 발생`을 남깁니다(실제 발송 없음). 대답이 없으면 한 번 더 묻고, 결과를 `fall_*` 행동으로 대화 노드에 보냅니다. |
| `care_navigation` | TF로 사람 위치를 `map`으로 변환해 Nav2 `NavigateToPose`에 요청하고, 도착 거리를 확인합니다. `sound_turn`은 도움을 부르는 소리 쪽으로 제자리 회전(Nav2 `Spin`)을 요청합니다. 주행 속도 토픽 `/cmd_vel`은 Nav2가 보냅니다. |
| `care_interaction` | `conversation`: 기존 AI 대화 앱(`robot_runtime.py` + Whisper 실행본)을 ROS에 연결한 대화 노드. `/perception/people`을 보고 먼저 말 걸기·대답하고, `check_on`이면 "괜찮으세요? 다치거나 아픈 곳이 있나요?"(Typecast)를 말하고, `fall_*` 결과에 맞는 안내를 말하며 대시보드에 낙상 상태를 표시합니다. `/interaction/state`, `/interaction/heard`를 보냅니다. `fall_check_in`: Gazebo 시험용 안부 음성과 모의 응답입니다. |
| `care_hardware` | `/robot/expression`에 따라 Gazebo LED를 켜고 끕니다. |
| `care_bringup` | 시뮬레이션과 실물의 실행 설정입니다. Gazebo는 기존 집 구조에서 만든 지도와 초기 위치를 사용합니다. |

`FallEvent.confidence`의 실물 값은 규칙 근거 수준으로 `suspect` 0.5, `confirmed` 1.0입니다. 떨어진 거리를 재지 못한 `confirmed`는 0.6이고, 대답이 없을 때 아직 누워 있으면 한 번 더 물은 뒤 가족 알림(모의)으로 넘어갑니다. 누운 이유를 모르는 `confirmed`는 0.5이고, 이때는 안부만 묻습니다([천천히 쓰러진 사람 확인](#천천히-쓰러진-사람-확인)). 모델 확률로 해석할 수 없어요. 실물 연결은 인식 ID가 없는 한 사람의 위치를 `unknown`으로 보냅니다.

## 부품이 오면 Orin에서

1. Orin에 저장소를 받습니다. 모델과 기존 AI 코드(`pose_fall_runtime.py`, `pose_tensorrt_test.py`, `face_identity.py`, `face_emotion.py`)는 같은 저장소의 `AI/orin`에 있는 파일을 사용합니다. `AI` 브랜치의 `AI/orin` 폴더를 쓰려면 실행할 때 `runtime_dir:=<저장소>/AI/orin`을 지정합니다.
2. Orin에서 ROS 2 Jazzy, `realsense2_camera`와 TensorRT 환경을 준비합니다. RealSense를 이미 사용 중인 로봇 앱이나 카메라 테스트를 종료한 뒤 아래 명령으로 센서부터 확인합니다.

   ```bash
   cd <care-robot 저장소>/ros2_ws
   bash run-real.sh
   ```

   기존 TensorRT·OpenCV 패키지가 `~/pyvenv`에만 있다면 아래처럼 경로를 지정합니다. ROS 2 Jazzy와 같은 Python 3.12 환경이어야 합니다.

   ```bash
   bash run-real.sh python_site_packages:="$HOME/pyvenv/lib/python3.12/site-packages"
   ```

3. Waffle Pi에서는 표준 TurtleBot3 bringup을 사용합니다. Orin과 Pi가 같은 ROS 도메인에서 `/scan`, `/odom`을 주고받는지 확인합니다. Orin에서는 실제 방의 지도와 Nav2를 준비하고, `map → odom → base_footprint`와 `base_footprint → D435 컬러 광학 프레임`이 연결됐는지 확인합니다. D435 장착 위치와 각도는 실측값으로 설정합니다. Nav2는 장애물 감지에 `/scan`을 사용하도록 설정합니다.
4. `run-real.sh`는 기본적으로 주행이 꺼져 있습니다. 지도와 장비 연결을 확인한 후 실물 주행을 별도로 시험할 때 `enable_motion:=true`를 지정합니다. LED·LCD·서보는 팀 시리얼 명령표에 맞춰 `care_hardware`에 연결할 부분입니다.

카메라가 이미 ROS 2 드라이버에서 실행 중이면 `start_camera:=false`를 사용합니다. 다른 모델 경로나 기존 낙상 코드 폴더는 `engine:=`과 `runtime_dir:=`로 지정합니다. 코드를 바꾼 뒤에는 `bash build.sh`로 다시 빌드합니다.

## 천천히 쓰러진 사람 확인

빠르게 넘어지지 않았거나 다른 사람 옆에서 쓰러지면 낙상 규칙에 걸리지 않습니다. 그래서 `realsense_fall`이 누운 자세가 7초 이어지는 사람을 따로 확인합니다(`lying_check.py`). 골반 높이(Depth)를 보고, PC의 Gemma에 이불이나 베개가 있는지 묻습니다. 누운 지 3초부터 미리 물어 최대 세 번 묻고, 같은 답이 두 번 나와야 믿습니다. Gemma가 늦으면 7초보다 더 걸리고, 18초까지 답이 모이지 않으면 모름으로 봅니다.

| 판단 | 로봇 |
| --- | --- |
| 이불·베개, 소파·침대, 눕지 않음 | 묻지 않음 |
| 맨바닥 | 안부를 묻고, 대답이 없으면 한 번 더 물은 뒤 `[모의] 가족 알림` |
| 모름(Gemma 끊김, 답이 갈림) | 안부만 묻고 알림 없이 기록. 30분에 한 번만 |

한 번 확인한 사람은 다음 때 새로 확인합니다.

- 10초 넘게 누운 자세가 보이지 않을 때. 카메라 높이를 넣었으면 2초 동안 서 있어도 됩니다.
- 묻지 않고 넘어간 사람이 0.4m 넘게 옮겨 가거나 침대에서 바닥 높이로 내려왔을 때. 이불 안에서 뒤척이는 정도로는 다시 확인하지 않습니다.

**기본값은 `lying_check:=log`이고, 판단을 로그에만 남깁니다.** Gemma가 이불을 잘 알아보는지 실제 사진으로 확인하지 않았기 때문입니다. 아래 순서로 확인한 뒤 켭니다.

1. 바닥에서 카메라까지의 높이(m)와 아래로 기운 각도를 재서 `camera_height_m:=`, `camera_tilt_deg:=`로 넣습니다. 맨바닥에 누웠을 때 로그의 `골반 높이`가 0.1~0.3m쯤이면 맞습니다. 0.35m보다 높으면 소파나 침대로 봅니다. 카메라가 목과 함께 움직이면 이 값은 맞지 않습니다.
2. `lying_photo_dir:=$HOME/lying_photos`로 켜고 이불 위와 맨바닥에 10초 넘게 누우면 판단에 쓴 사진이 한 장씩 저장됩니다. 집 안 사진이므로 저장소에 넣지 않습니다.
3. 사진을 `floor`, `bedding`, `sofa_bed`, `not_lying` 폴더로 나눈 뒤 `ros2 run care_perception lying_photos ~/lying_photos`로 맞은 수를 봅니다.
4. 결과가 괜찮으면 `lying_check:=on`으로 켭니다. 카메라 높이를 넣지 않으면 켜도 묻지 않습니다. 완전히 끄려면 `lying_check:=off`입니다.

- 이불 위에서 천천히 의식을 잃은 사람은 자는 사람과 구분하지 못합니다. 빠르게 쓰러지는 경우는 기존 낙상 규칙이 이불 위에서도 알립니다.
- 머리나 발이 카메라 쪽을 향해 누우면 누운 자세로 보지 못할 수 있습니다. 누운 사람이 여럿이면 한 명만 확인합니다.
- 맨바닥에서 낮잠을 자면 물을 수 있고, 깊이 잠들어 대답이 없으면 알림까지 갑니다.

## 사람 인식 `/perception/people` (Orin 전용)

`run-real.sh`를 실행하면 `people_tracker`가 함께 켜집니다. Gazebo에는 실제 얼굴이 없어서 Orin과 D435에서만 확인할 수 있습니다.

장면 판단과 대화는 PC의 Gemma 서버 하나를 씁니다. Orin에서 `start-mobi-ros.sh`를 실행하기 전에 PC에서 `AI\gemma\start-mobi-ros-pc.cmd`를 켜 두세요. PC `127.0.0.1:8081`의 Gemma를 SSH 터널로 Orin `127.0.0.1:18081`에 연결하며, 두 쪽 모두 외부에는 열지 않습니다([AI/orin/README.md](../../../AI/orin/README.md#2-서버-실행-순서)).

| 필드 | 어디서 오나 | 비고 |
| --- | --- | --- |
| `person_id`, `id_confidence` | `AI/orin/face_identity.py` (등록 얼굴) | 등록 기준 0.45 미만이면 `unknown`, 신뢰도 0 |
| `face_emotion` | Gemma 표정 5회 다수결 + `AI/orin/face_emotion.py` 평소 대비 상태 | 기존 대화 코드와 같은 규칙. Gemma의 슬픔·화남을 표정 모델이 뒷받침하지 않으면 `unknown`. Gemma가 판단 못 하면 `unknown` |
| `valence` | `AI/orin/face_emotion.py` | 표정 모델 점수 그대로 (-1~+1) |
| `position` | 얼굴 중심의 정렬된 Depth | 카메라 광학 좌표(m). Depth가 없으면 NaN |
| `action` | Gemma(`vlm_url`, 기본 `http://127.0.0.1:18081/v1/chat/completions`), 사람이 보인 최근 3회 다수결 | 기존 대화 코드와 같은 프롬프트와 JSON 형식. Gemma·터널이 끊겼거나 15초 안에 답이 없거나, 지금 보내는 사람을 찍은 판단이 3회 미만이거나, 그중 가장 최근 것이 20초(`vlm_max_age_s`, 사진 프레임을 받은 시각 기준)를 넘으면 `other` |

- 보이는 사람을 모두(최대 3명) 보냅니다. 목록의 첫 사람이 대표이고, 대화와 먼저 말 걸기는 대표를 봅니다([여러 명](#여러-명이-보일-때)). 사람이 없으면 빈 목록을 보냅니다. 얼굴이 막 안 보이기 시작해 Gemma 판단이 모이는 동안은 사람이 있다고 보고 `unknown`/`other`(판단 중)로 보냅니다. 판단이 20초 동안 모이지 않으면 빈 목록으로 바꿉니다.
- 표정·동작 다수결은 판단을 보낼 때 화면에 있던 사람(`person_id`)별로 따로 셉니다. 사람이 바뀌면 앞사람의 판단은 쓰지 않습니다. 20초 제한은 그 사람의 가장 최근 판단에만 적용하므로 다수결에는 더 오래된 판단이 섞일 수 있습니다. 판단 사이가 20초 넘게 비었으면 그 앞의 판단은 쓰지 않습니다. 등록되지 않은 사람끼리는 모두 `unknown`으로 나가지만, 번호가 이어지는 동안은 안에서 따로 셉니다.
- 얼굴은 안 보이지만 Gemma가 사람을 봤으면(예: 손으로 얼굴 가림) `person_id`가 `unknown`인 한 명을 보냅니다. 동작(`cover_face` 등)은 그대로 들어갑니다. 얼굴이 다시 1초 이상 계속 보이면 그 전에 찍은 `cover_face` 판단은 쓰지 않습니다. 오감지를 줄이려고 `cover_face`는 같은 사진에서 얼굴이 검출되지 않은 판단이 연속 3회일 때만 인정합니다.
- 카메라 영상이 1초 넘게 분석되지 않으면 보내지 않습니다. 받는 쪽은 이를 인식 노드 멈춤으로 봅니다.
- 장면 판단 요청은 이 노드만 보냅니다(대화 요청은 `conversation` 노드가 같은 Gemma 서버로 보냅니다). `AI/orin/robot-start.sh`로 켜는 독립 앱(`voice_vision_chat_whisper.py` → `robot_runtime.py`)도 카메라를 직접 열기 때문에 동시에 켜지 않습니다.
- Gemma 서버는 요청을 하나씩 처리합니다(`-np 1`). 대화 노드가 대답을 만드는 동안(`/interaction/state`가 `thinking`) 새 장면 판단을 보내지 않고, 이미 보낸 판단은 연결을 끊어 서버가 멈추게 해서 대화가 뒤로 밀리지 않게 합니다. `thinking`이 20초(`vlm_pause_max_s`)를 넘으면 다시 판단하고, `vlm_pause_on_talk:=false`로 끌 수 있습니다.
- 끄려면 `people:=false`, Gemma 없이 시험하려면 `use_vlm:=false`를 지정합니다. 다른 서버 주소는 `vlm_url:=`로 지정하며, 대시보드의 Gemma 상태도 이 주소로 확인합니다.
- 평소에는 동작만 짧게 묻고, 동작이 확정된 뒤에만 장면 설명, 장면 값(방, 자세, 분위기, 태도, 위험물), 옷차림 중 하나를 덧붙여 묻습니다. 새 동작이 보이면 쉬지 않고 바로 다시 물어 확인합니다. 확정에 필요한 횟수는 그대로입니다.
- 장면 값은 `/perception/gemma_context`로 정책 노드에 보냅니다. 숫자는 최근 3번의 가운데 값이고, 쓰러짐 의심은 두 번 이어서 그렇게 봤을 때만 보냅니다. 옷차림은 일치 정도(0~1)만 보냅니다.
- 장면 판단 10번마다 걸린 시간의 평균과 최대를 `people_tracker` 로그(`Gemma 장면 판단 시간`)에 남깁니다.

### 여러 명이 보일 때

`realsense_fall`이 YOLO가 찾은 몸에 사람마다 번호를 붙여(MOT, `AI/orin/person_mot.py`) `/perception/tracks`로 보내고, `people_tracker`가 같은 프레임의 얼굴을 그 번호와 묶습니다. 모델을 더 쓰지 않습니다.

| 무엇 | 여러 명일 때 |
| --- | --- |
| 낙상 | 사람마다 따로 봅니다. 한 명이 서 있어도 다른 사람의 낙상을 알립니다. 두 사람이 겹쳐 보일 때의 낙상은 5초 동안 누워 있으면 안부를 묻고, 대답이 없는데 아직 누워 있으면 가족에게 알립니다 |
| 이름 | 얼굴(SFace)로 확인한 이름이 번호를 따라갑니다. 뒤돌아 있어도 몸이 계속 보이면 이름을 잊지 않습니다 |
| 표정, 평소 표정 | 사람마다 따로 모읍니다. 등록된 사람은 나갔다 와도 평소 표정을 이어 씁니다 |
| Gemma 판단 | 그 사람만 잘라서 보냅니다. 세 번에 두 번은 대표, 한 번은 나머지 사람입니다. 방과 분위기를 묻는 질문은 사진 전체를 보냅니다 |
| 대표 | 가장 큰 얼굴입니다. 다른 얼굴이 1.5배 넓은 채로 1.5초 이어지거나 대표가 1.5초 넘게 얼굴을 돌리면 바꿉니다 |

- 몸이 없는 얼굴(사진)과 실제 너비가 사람 얼굴과 다른 얼굴은 대표가 아닌 사람으로 세지 않습니다.
- 몸과 옷으로 사람을 다시 알아보는 모델(Re-ID)은 쓰지 않습니다. 등록되지 않은 사람이 2초 넘게 나갔다 오면 새 사람으로 봅니다.
- `multi_person:=false`로 켜면 얼굴은 예전처럼 가장 큰 얼굴 한 명만 봅니다. 낙상은 늘 사람마다 봅니다.

```bash
bash run-real.sh python_site_packages:="$HOME/pyvenv/lib/python3.12/site-packages"
# 다른 터미널에서
source /opt/ros/jazzy/setup.bash && source ~/mobi_fall_ros2_build/install/local_setup.bash
ros2 topic hz /perception/people     # 약 5Hz
ros2 topic echo /perception/people
```

## 대화 노드 `conversation` (Orin 전용)

`run-real.sh`를 실행하면 기본으로 함께 켜집니다. `AI/orin`의 대화 앱 코드를 불러서 씁니다. PC의 Whisper로 받아쓰려면 `run-real.sh` 대신 `start-mobi-ros.sh`로 실행합니다. `run-real.sh`를 바로 실행하면 `STT_URL`을 따로 지정하지 않는 한 Orin에서 Whisper를 돌립니다. 두 스크립트는 빌드 폴더도 다릅니다(`~/mobi_fall_ros2_build`, `~/mobi_ai_readme_build`).

| 하는 일 | 쓰는 코드 |
| --- | --- |
| 호출 | `wake_gate.py`. "모비야"라고 부르면 대답 |
| 듣기 | `voice_vision_chat_whisper.py`의 Whisper (마이크·녹음 설정은 `robot_runtime.py` 그대로) |
| 대사 | `robot_runtime.make_line` (PC의 Gemma, 기억·약·응급·날씨·시간 대답은 코드가 바로 함. Gemma가 끊기면 Orin의 카나나 1.3B, 그것도 없으면 고정 문장) |
| 말하기 | `robot_runtime.Speaker` (Typecast 은경, 인터넷이 끊기면 Supertonic 3 Sarah) |
| 관찰 | 카메라 대신 `/perception/people` 구독. 장면 판단은 `people_tracker`만 요청합니다 |
| 먼저 말 걸기 | 기존 규칙 그대로 (사람 등장·웃음·얼굴 가림·표정 흐름, 간격 설정 포함) |

- **호출:** "모비야"라고 부르면 "네, 말씀하세요."라고 답하고 듣습니다. "모비야, 몇 시야?"처럼 한 번에 말해도 됩니다. 마지막 말이 끝나고 15초(`wake_gate.TALK_S`) 동안은 부르지 않고 이어서 말할 수 있고, 그 뒤에는 다시 불러야 합니다.
- **부르지 않아도 듣는 경우:** 로봇이 먼저 말을 건 뒤 15초, 낙상 안부에 대한 대답, 응급 표현(`robot_runtime.EMERGENCY`)과 "도와줘".
- 그 밖에 부르지 않은 말은 받아쓴 뒤 버립니다. 내용을 화면, 로그, 기록, `/interaction/heard`에 남기지 않습니다. 기다리는 동안 `/interaction/state`는 `idle`이고 대시보드 마이크 상태는 `'모비야' 기다리는 중`입니다. 호출어 없이 쓰려면 `wake_word:=false`를 지정합니다.
- Gemma 서버 문맥이 2048토큰이라 시스템 문장, 대화 기록, 이번 질문을 합쳐 1500자(`SLM_PROMPT_CHARS`)를 넘으면 오래된 대화부터 뺍니다. 글자 수는 토큰 수의 어림값이라, 서버가 400(문맥 초과 등)으로 거절하면 대화 기록을 빼고 한 번 더 요청합니다. 그래도 안 되면 그 한 번만 고정 문장으로 답합니다.
- 대답이 8초(`SLM_TIMEOUT`)를 넘기면 그 한 번은 고정 문장입니다. 이때 Gemma `/health`가 1초 안에 답하면(서버는 살아 있고 바쁨) 다음 대답은 바로 다시 시도하고, `/health`도 답이 없을 때만 30초(`SLM_RETRY_SEC`) 동안 고정 문장으로 답합니다.
- `start-mobi-ros.sh`는 Orin에 작은 모델(카나나 1.3B, `AI/orin/backup-model.sh`, 포트 18099)도 켜 둡니다. PC와 끊기면 이 모델이 대답하고 Orin의 SenseVoice(설치하지 않았으면 느린 Whisper)가 받아쓰며, PC가 돌아오면 10초 안에 다시 PC를 씁니다. 메모리가 모자라면 켜지 않습니다. `MOBI_BACKUP=0`이면 쓰지 않습니다. 인터넷이 끊겨 Typecast를 못 쓰면 Orin의 Supertonic 3(Sarah)로 말합니다. `bash AI/orin/setup-backup-voice.sh`로 한 번 설치해야 합니다.
- 대화 모델 주소는 `robot_runtime.py`의 `SLM_URL`(기본 Gemma 18081)이며 Orin에서 `MOBI_SLM_URL` 환경 변수로 바꿀 수 있습니다.
- 기존 대화 앱(`AI/orin/robot-start.sh`)과 동시에 켜지 않습니다. 마이크와 스피커를 같이 쓰기 때문입니다.
- `memory.db`, `chat_log.csv`는 `talk_runtime_dir`(`run-real.sh`에서 기본 `AI/orin`)에 그대로 씁니다.
- 대화 노드를 켜면 낙상 안부는 대화 노드가 말하고(`fall_check_in` 꺼짐), 대답은 `care_emotion`이 판단합니다.
- 대화 노드 없이 시험하려면 `conversation:=false`를 지정합니다. 이때는 예전처럼 `fall_check_in`이 안부를 말합니다.
- `run-real.sh`는 같은 저장소의 `AI/orin`을 인식과 대화에 연결합니다. 별도 경로를 사용할 때는 `runtime_dir:=`와 `talk_runtime_dir:=`로 지정합니다.

```bash
bash run-real.sh python_site_packages:="$HOME/pyvenv/lib/python3.12/site-packages"
# 다른 터미널
ros2 topic echo /interaction/state
ros2 topic echo /interaction/heard
```

### 소리 난 쪽으로 돌아보기

ReSpeaker는 한 프로그램만 열 수 있어서, 대화 노드가 듣는 녹음에서 소리도 함께 봅니다(`sound_watch.py`). `sound_watch:=false`로 끕니다.

| 들은 것 | 보내는 토픽 | 로봇 |
| --- | --- | --- |
| "도와줘"나 응급 표현 | `/audio/doa` (`kind: help`) | `care_navigation`의 `sound_turn`이 그쪽으로 제자리 회전 |
| "모비야"와 이어진 말 | `/audio/doa` (`kind: voice`) | 돌지 않음 |
| 짧고 큰 소리("쿵") | `/audio/noise_event` | 방향을 알 때만 제자리 회전 |

- **바퀴:** `enable_motion:=true`이고 Nav2가 켜져 있어야 돕니다. 기본값에서는 `주행이 꺼져 있어 돌지 않음`만 남깁니다. 정면 25도 안쪽이면 돌지 않고, 한 번 돌면 15초 쉽니다. 낙상 대응이 시작되면 멈춥니다.
- **방향 보정(필수):** 정면과 오른쪽에서 잰 각도를 `~/.config/care-robot/env`에 `export MOBI_DOA_FRONT=…`, `export MOBI_DOA_RIGHT=…`로 넣습니다. 재는 방법과 PyUSB·USB 권한은 [마이크 설명](../../../AI/gemma/voice/README.md#말한-방향은-어떻게-알까요)에 있습니다. 보정값이 없으면 방향을 보내지 않습니다.
- **정면이 아닌 쪽에서 난 말:** 방향을 보정했으면, 대화 중에는 정면과 "모비야"라고 부른 쪽(각각 좌우 45도)에서 난 말만 듣습니다. 그 밖의 말(TV, 옆 사람)은 넘어갑니다. "모비야"로 부른 말, 도움 요청, 낙상 안부의 대답, 넘어지신 직후의 말은 방향과 상관없이 듣고, 방향을 모르면 모두 듣습니다. 마이크가 돌아가면 다시 보정해야 하며 `voice_direction:=false`로 끕니다.
- **"쿵" 기준:** `bang_rms`(기본 15000)는 2026-12-30 Orin에서 정했습니다. 8000일 때는 교실의 생활 소음(8100~12200)에도 갸우뚱했습니다. 기준의 절반을 넘으면 로그에 세기가 나오니 다른 곳에서는 다시 맞춥니다. ReSpeaker는 말소리의 방향만 알려 주므로 "쿵"은 방향을 모를 때가 많을 수 있습니다.
- 로봇이 말하는 동안과 대화를 일시정지한 동안의 소리는 듣지 못합니다.
- 돌아보기만 하고 낙상으로 판정하지는 않습니다. 이미 누워 있는 사람은 낙상 감지가 알리지 않습니다.

| 대답 해석 (`care_emotion/reply_rules.py`) | 예 |
| --- | --- |
| 괜찮음 | 괜찮아요, 일어났어, 안 아파, 다친 데 없어 |
| 도움 필요 | 도와주세요, 아파, 괜찮지 않아, 어지러워, 가슴이 답답해 → 도움 요청 안내 |
| 급함 | 못 일어나겠어, 119, 살려줘, 쓰러졌어, 숨을 못 쉬겠어 → 119 전화 안내 |
| 판단 못 함 | "네"를 포함한 그 밖의 말 → 계속 기다림. 10초 지나면 가족 알림(모의)을 먼저 남기고 한 번 더 묻고, 다시 5초 지나면 무응답. 알림 뒤 괜찮다고 하면 괜찮다는 알림을 이어서 남김 |

### 말과 표정이 겹치지 않게 하는 규칙

`rl_training`의 정책 노드(`care_policy_node.py`)처럼 `/emotion/action`과 `/robot/expression`을 함께 보내는 노드가 있을 때의 규칙입니다.

- **말:** 스스로 먼저 말 걸 때와 `greet` 요청에 같은 간격(`PROACTIVE_COOLDOWN` 30초, `QUIET_AFTER_TALK` 15초, `SAME_OPENER_GAP` 300초)을 적용합니다. 받은 지 10초가 넘은 `greet`는 버립니다.
- **낙상 중 말:** 낙상이 확정되면 안부 결과가 나올 때까지(최대 60초), 도움 필요·무응답이면 그 뒤 30초 동안(계속 누워 있으면 최대 120초) 인사나 심심풀이 말을 먼저 걸지 않습니다. 얼굴을 가리거나 슬퍼 보이면 그동안에도 괜찮은지 묻습니다. "모비야"라고 부르면 그대로 대답합니다.
- **낙상 중 표정:** 낙상 대응 중과 도움 필요·무응답 뒤 30초 동안(계속 누워 있으면 최대 120초) 다른 노드가 표정을 바꾸면 `fall_response`가 걱정 표정을 다시 보냅니다. 잠깐 다른 표정이 보일 수 있습니다.
- 정책 노드가 `greet`로 말을 걸게 할 때는 `proactive:=false`로 대화 노드의 먼저 말 걸기를 끕니다. 기본은 `true`입니다.
- `touch_emotion`과 정책 노드는 둘 다 평소 표정을 정하므로 함께 켜지 않습니다. 지금 launch는 둘 다 켜지 않습니다.

같은 낙상의 안부·듣기·대답·결과는 `action_id`로 짝을 맞춥니다. 판정이 60초 동안 오지 않으면 대화 노드는 일반 대화로 돌아갑니다. 가족이나 119에 실제로 연락하는 기능은 없습니다.

## 대시보드 (Orin 전용)

기존 웹 대시보드(`dashboard_server.py`)를 대화 노드 안에서 켭니다. Orin 방화벽이 Wi-Fi에서 8090 직접 접속을 막으므로, PC에서 `AI/gemma/start-mobi-ros-pc.cmd`가 여는 SSH 터널 주소 `http://127.0.0.1:18090/`으로 엽니다([AI/legacy/SETUP.md](../../../AI/legacy/SETUP.md)의 방화벽 설명 참고). 시스템 상태의 `Gemma 서버 (장면·대화)`는 30초마다 Gemma `/health`를 확인합니다. 관리자 PIN 설정 방법은 기존과 같습니다.

| 화면 | 어디서 받나 |
| --- | --- |
| 카메라 영상 | D435 컬러 토픽 (`color_topic`) |
| 사용자·표정·동작 | `/perception/people` |
| 대화 내용·마이크 상태·대화 일시정지 | 대화 노드 |
| 기억 보기·삭제, 목소리 설정 | 대화 노드 (`memory_store`, Typecast) |
| 얼굴 등록 | `/perception/register_face` 액션 → `people_tracker`가 카메라로 등록 (피드백으로 진행률, 실패 이유는 `reason`) |
| 사용자 목록·이름 바꾸기 | `runtime_dir`의 얼굴 특징값 파일 |

- 얼굴 등록 중에는 기존처럼 대화가 멈춥니다. 등록이 끝나면 대시보드에서 대화를 다시 켭니다.
- 얼굴 ID는 기존 규칙대로 최근 7번 중 5번 이상 같아야 확정합니다.
- 낙상 자세 그래프(`pose`)는 아직 토픽이 없어 표시하지 않습니다.
- 끄려면 `dashboard:=false`를 지정합니다.

## 실행 설정 (`run-real.sh`)

- `~/.config/care-robot/env`(Typecast 키, 대시보드 PIN)를 `AI/orin/robot-start.sh`처럼 자동으로 읽습니다.
- `python_site_packages:=`를 적지 않으면 `~/pyvenv/lib/python3.12/site-packages`를 자동으로 씁니다(`ROBOT_VENV`로 바꿀 수 있음).
