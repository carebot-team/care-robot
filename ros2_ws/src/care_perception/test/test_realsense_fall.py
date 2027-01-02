"""괜찮다고 해서 일어난 뒤 곧 다시 쓰러져도 새 낙상으로 알리는지, 실제 낙상 추적기로 시험한다. 카메라와 YOLO는 쓰지 않는다."""

from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace

import pytest

pytest.importorskip("care_interfaces.msg")
from std_msgs.msg import Header  # noqa: E402

from care_interfaces.msg import FallEvent, RobotAction  # noqa: E402
from care_perception import realsense_fall  # noqa: E402
from care_perception.fall_watch import UNMEASURED_CONFIDENCE  # noqa: E402

ORIN = Path(__file__).resolve().parents[4] / "AI/orin"
STAND = dict(center_y=0.45, box_ratio=0.4, torso_angle=5.0, fall_like=False, depth_y_m=0.0)
LIE = dict(center_y=0.80, box_ratio=2.0, torso_angle=85.0, fall_like=True, depth_y_m=0.6)


@pytest.fixture
def watch(monkeypatch):
    pose = ModuleType("pose_tensorrt_test")   # TensorRT가 없는 PC에서도 추적기만 불러온다
    pose.DEFAULT_ENGINE = pose.TensorRTPose = pose.decode_pose = pose.draw_pose = pose.letterbox = None
    monkeypatch.setitem(sys.modules, "pose_tensorrt_test", pose)
    monkeypatch.setitem(sys.modules, "cv2", ModuleType("cv2"))
    monkeypatch.delitem(sys.modules, "pose_fall_runtime", raising=False)
    monkeypatch.syspath_prepend(str(ORIN))
    from pose_fall_runtime import FallMetrics, MotionFallTracker

    tracker = MotionFallTracker()
    now, events = [100.0], []
    monkeypatch.setattr(realsense_fall, "time", SimpleNamespace(monotonic=lambda: now[0]))
    node = realsense_fall.RealSenseFall.__new__(realsense_fall.RealSenseFall)
    node.processor = SimpleNamespace(tracker=tracker, dismiss_fall_alert=lambda key=None: tracker.dismiss_fall_alert())
    node.watches, node.fallen = {}, None
    node.get_logger = lambda: SimpleNamespace(info=lambda text: None)
    sure = []

    def publish(header, position, level, confidence=1.0):
        events.append(level)
        if level == FallEvent.CONFIRMED:
            sure.append(confidence)

    node.publish_event = publish

    def see(posture, seconds, crowded=False):
        """그 자세로 seconds초 동안 10fps로 보인다."""
        for _ in range(round(seconds * 10)):
            now[0] += 0.1
            metrics = FallMetrics(wide=False, tilted=False, low=False, depth_x_m=0.0, depth_m=2.0, **posture)
            state, _, motion = tracker.update(metrics, now[0])
            node.handle_persons(Header(), {"persons": [dict(
                motion, key=1, visible=True, crowded=crowded, state=state, depth_x_m=0.0,
                fall_like=posture["fall_like"], depth_y_m=posture["depth_y_m"], depth_m=2.0)]})

    def gone(seconds):
        """화면에 사람이 안 보인다."""
        for _ in range(round(seconds * 10)):
            now[0] += 0.1
            state, _, motion = tracker.update(None, now[0])
            node.handle_persons(Header(), {"persons": [dict(
                motion, key=1, visible=False, crowded=False, state=state, fall_like=False, depth_x_m=None,
                depth_y_m=None, depth_m=None)]})

    see(STAND, 3)
    return SimpleNamespace(gone=gone, node=node, see=see, sure=sure, falls=lambda: events.count(FallEvent.CONFIRMED))


def test_second_fall_soon_after_okay_is_reported(watch):
    watch.see(LIE, 5)
    assert watch.falls() == 1
    watch.node.on_action(RobotAction(type=RobotAction.FALL_OK))
    watch.see(STAND, 4)   # 첫 낙상에서 9초 뒤, 15초 경고 유지 안
    watch.see(LIE, 3)
    assert watch.falls() == 2


def test_fall_without_distance_only_asks(watch):
    """카메라에 가까워 거리를 못 재면 안부만 묻게 신뢰도를 낮춘다."""
    watch.see(dict(STAND, depth_y_m=None), 3)
    watch.see(dict(LIE, depth_y_m=None), 4)
    assert watch.sure == []
    watch.see(dict(LIE, depth_y_m=None), 3)
    assert watch.sure == [UNMEASURED_CONFIDENCE]


def test_bending_down_is_not_a_fall(watch):
    """가까이서 숙였다 3초 만에 일어나기를 되풀이해도 묻지 않고, 그 뒤 진짜 낙상은 바로 받는다."""
    near = dict(depth_y_m=None)
    for _ in range(3):
        watch.see(dict(STAND, **near), 3)
        watch.see(dict(LIE, **near), 3)
    watch.see(dict(STAND, **near), 3)
    assert watch.sure == []
    watch.see(STAND, 3)
    watch.see(LIE, 2)
    assert watch.sure == [1.0]


def test_falling_out_of_view_is_still_asked(watch):
    watch.see(dict(STAND, depth_y_m=None), 3)
    watch.see(dict(LIE, depth_y_m=None), 2)
    watch.gone(4)
    assert watch.sure == [UNMEASURED_CONFIDENCE]


def test_fall_while_overlapping_someone_only_asks(watch):
    """두 사람이 겹쳐 보이면 관절과 거리가 섞일 수 있어 확실한 낙상으로 보내지 않는다. 안부부터 묻게 한다."""
    watch.see(LIE, 7, crowded=True)
    assert watch.sure == [UNMEASURED_CONFIDENCE]


def test_measured_fall_alerts(watch):
    watch.see(LIE, 5)
    assert watch.sure == [1.0]


def test_staying_down_after_okay_is_not_a_new_fall(watch):
    watch.see(LIE, 5)
    watch.node.on_action(RobotAction(type=RobotAction.FALL_OK))
    watch.see(LIE, 30)
    assert watch.falls() == 1


def test_other_results_keep_the_alert(watch):
    watch.see(LIE, 5)
    watch.node.on_action(RobotAction(type=RobotAction.FALL_HELP))
    watch.see(LIE, 30)
    assert watch.falls() == 1


def test_person_lying_behind_a_standing_visitor_is_listed(monkeypatch):
    """화면에 더 크게 보이는 방문객이 서 있어도 뒤에 누운 사람을 상태에 넣는다. TensorRT 추론만 가짜다."""
    np, _ = pytest.importorskip("numpy"), pytest.importorskip("cv2")

    def person(box, shoulder, hip):
        keypoints = np.zeros((17, 3), dtype=np.float32)
        keypoints[[5, 6]], keypoints[[11, 12]] = (*shoulder, 0.9), (*hip, 0.9)
        return {"box": np.array(box, dtype=np.float32), "keypoints": keypoints, "score": 0.9}

    visitor = person((20, 20, 220, 470), (120, 130), (120, 270))
    lying = person((330, 330, 600, 410), (390, 370), (490, 372))
    sitting = person((330, 330, 500, 440), (410, 345), (410, 420))    # 바닥에 다리를 뻗고 앉음
    seen = [visitor, lying]
    pose = ModuleType("pose_tensorrt_test")
    pose.DEFAULT_ENGINE = "none"
    pose.TensorRTPose = lambda path: SimpleNamespace(infer=lambda x: None, close=lambda: None)
    pose.letterbox = lambda image: (None, 1.0, 0, 0)
    pose.decode_pose = lambda *args: seen
    pose.draw_pose = lambda image, detections, threshold: image.copy()
    monkeypatch.setitem(sys.modules, "pose_tensorrt_test", pose)
    monkeypatch.delitem(sys.modules, "pose_fall_runtime", raising=False)
    monkeypatch.syspath_prepend(str(ORIN))
    from pose_fall_runtime import FallPoseProcessor

    processor = FallPoseProcessor()
    frame = dict(depth_image=np.full((480, 640), 2000, dtype=np.uint16), depth_scale=0.001,
                 depth_intrinsics=SimpleNamespace(fx=600.0, fy=600.0, ppx=320.0, ppy=240.0))
    image = np.zeros((480, 640, 3), dtype=np.uint8)
    _, status = processor.process_bgr(image, **frame)
    assert status["people"] == 2 and [p["box"] for p in status["lying"]] == [(330.0, 330.0, 600.0, 410.0)]
    assert status["lying"][0]["position"] == pytest.approx((170 / 300, 132 / 300, 2.0))
    seen[:] = [visitor, sitting]
    assert processor.process_bgr(image, **frame)[1]["lying"] == []
    monkeypatch.delitem(sys.modules, "pose_fall_runtime")


def test_onnx_model_runs_on_cpu_without_tensorrt(monkeypatch):
    """메모리가 모자라 .onnx로 켜면 TensorRT를 부르지 않고 CPU로 돌린다."""
    np, cv2 = pytest.importorskip("numpy"), pytest.importorskip("cv2")
    used = {}

    class Session:
        def __init__(self, path, options, providers):
            used["providers"] = providers

        def get_inputs(self):
            return [SimpleNamespace(name="images", shape=[1, 3, 320, 320])]

        def get_outputs(self):
            return [SimpleNamespace(shape=used["shape"])]

        def run(self, outputs, feed):
            assert feed["images"].shape == (1, 3, 320, 320)
            return [np.zeros((1, 56, 2100), "f4")]

    ort = ModuleType("onnxruntime")
    ort.SessionOptions = lambda: SimpleNamespace(add_session_config_entry=lambda key, value: None)
    ort.InferenceSession = Session
    monkeypatch.setitem(sys.modules, "onnxruntime", ort)
    monkeypatch.setitem(sys.modules, "tensorrt", None)          # 부르면 ImportError
    for name in ("pose_tensorrt_test", "pose_fall_runtime", "pose_onnx"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    monkeypatch.syspath_prepend(str(ORIN))
    from pose_fall_runtime import FallPoseProcessor

    used["shape"] = [1, 56, 8400]
    with pytest.raises(RuntimeError):                            # 다른 크기로 만든 모델
        FallPoseProcessor("pose.onnx")
    used["shape"] = [1, 56, 2100]
    _, result = FallPoseProcessor("pose.onnx").process_bgr(np.zeros((480, 640, 3), "u1"))
    assert used["providers"] == ["CPUExecutionProvider"] and result["persons"] == []
