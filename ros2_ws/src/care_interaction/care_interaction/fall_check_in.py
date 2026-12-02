"""Play the check-in only after care_emotion requests it."""

import base64
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess

import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile

from care_interfaces.msg import InteractionState, NavigationResult, Person, RobotAction


CHECK_IN = "괜찮으세요?"


def speak(wav_file):
    commands = []
    if wav_file and Path(wav_file).is_file():
        for player in ("pw-play", "aplay"):
            if shutil.which(player):
                commands.append([player, wav_file])
    if shutil.which("espeak-ng"):
        commands.append(["espeak-ng", "-v", "ko", CHECK_IN])
    if shutil.which("powershell.exe"):
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "$voice = [System.Speech.Synthesis.SpeechSynthesizer]::new(); "
            "$ko = $voice.GetInstalledVoices() | Where-Object { "
            "$_.Enabled -and $_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq 'ko' "
            "} | Select-Object -First 1; if (!$ko) { exit 1 }; "
            "$voice.SelectVoice($ko.VoiceInfo.Name); $voice.SetOutputToDefaultAudioDevice(); "
            f"$voice.Speak('{CHECK_IN}'); $voice.Dispose()"
        )
        encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
        commands.append(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded])
    for command in commands:
        try:
            result = subprocess.run(
                command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=7
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0:
            return True
    return False


class FallCheckIn(Node):
    def __init__(self):
        super().__init__("fall_check_in")
        self.declare_parameter("wav_file", "")
        self.declare_parameter("hold_seconds", 2.0)
        self.declare_parameter("sim_reply", "")
        # Only the Gazebo launch enables scripted replies.
        self.sim_reply = ""
        if self.get_parameter("use_sim_time").value:
            self.sim_reply = self.get_parameter("sim_reply").value
            if self.sim_reply not in ("", "ok", "help", "silent"):
                raise ValueError("sim_reply에는 ok, help, silent 중 하나를 지정해 주세요.")
        self.sim_approach_id = 0
        self.sim_finished_id = 0
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.future = None
        self.release_at = None
        self.action_id = 0
        self.person_id = Person.UNKNOWN_ID
        qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.status = self.create_publisher(InteractionState, "/interaction/state", qos)
        self.create_subscription(RobotAction, "/emotion/action", self.on_action, 10)
        if self.sim_reply:
            self.create_subscription(
                NavigationResult, "/navigation/result", self.on_navigation_result, 10
            )
        self.create_timer(0.1, self.poll)
        self.publish_state(InteractionState.IDLE)

    def publish_state(self, state):
        status = InteractionState()
        status.header.stamp = self.get_clock().now().to_msg()
        status.state = state
        status.person_id = self.person_id
        self.status.publish(status)

    def on_action(self, action):
        if self.sim_reply and action.type == RobotAction.APPROACH:
            if action.action_id != self.sim_finished_id:
                self.sim_approach_id = action.action_id
            return
        if (
            action.type != RobotAction.CHECK_ON
            or action.action_id == self.action_id
            or self.future is not None
            or self.release_at is not None
        ):
            return
        self.action_id = action.action_id
        self.person_id = action.target_person_id
        self.publish_state(InteractionState.SPEAKING)
        self.get_logger().info(f"모비: {CHECK_IN}")
        self.future = self.worker.submit(speak, self.get_parameter("wav_file").value)

    def on_navigation_result(self, result):
        if result.result in (NavigationResult.FAILED, NavigationResult.CANCELED):
            self.log_sim_reply(result.action_id, "unreachable")

    def log_sim_reply(self, action_id, reply):
        if not self.sim_approach_id or action_id != self.sim_approach_id:
            return
        self.sim_approach_id = 0
        self.sim_finished_id = action_id
        if reply == "ok":
            self.get_logger().info("[모의] 대상자: 괜찮아요 · 가족 알림 없음")
            return
        reason = {
            "help": "대상자: 도와주세요",
            "silent": "대상자 무응답",
            "unreachable": "접근 실패 또는 취소 · 응답 확인 불가",
        }[reply]
        self.get_logger().warning(f"[모의] 가족 알림 발생 · {reason}")

    def poll(self):
        now = self.get_clock().now().nanoseconds
        if self.future is not None and self.future.done():
            if not self.future.result():
                self.get_logger().warning("음성 출력 장치나 한국어 음성을 확인해 주세요.")
            self.future = None
            self.release_at = now + int(self.get_parameter("hold_seconds").value * 1e9)

        if self.release_at is not None and now >= self.release_at:
            if self.sim_reply:
                self.log_sim_reply(self.action_id, self.sim_reply)
            self.person_id = Person.UNKNOWN_ID
            self.publish_state(InteractionState.IDLE)
            self.release_at = None


def main():
    rclpy.init()
    node = FallCheckIn()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.worker.shutdown(wait=False, cancel_futures=True)
        node.destroy_node()
        rclpy.try_shutdown()
