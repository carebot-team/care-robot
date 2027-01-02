"""낙상용 YOLO11n-pose를 CPU로 돌린다. Orin 메모리가 모자랄 때 TensorRT 대신 쓴다.

Orin은 GPU를 쓰는 프로그램마다 GPU 준비물을 따로 올리므로, 이 모델을 CPU로 옮기면 그만큼이 통째로 빈다.
모비를 켤 때 엔진 자리에 .onnx를 주면 이 파일이 쓰인다: ~/mobi.sh engine:=$HOME/models/yolo11n-pose-320.onnx
CPU를 더 쓰므로 카메라 영상이 빠지지 않는지 함께 본다.
"""

from pathlib import Path

import numpy as np

THREADS = 2


class OnnxPose:
    """TensorRTPose와 같은 입력(1, 3, 320, 320)과 출력(1, 56, 2100)"""

    def __init__(self, path: Path) -> None:
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = THREADS
        options.enable_cpu_mem_arena = False        # 쓴 메모리를 쥐고 있지 않게
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name
        shapes = self.session.get_inputs()[0].shape, self.session.get_outputs()[0].shape
        if shapes != ([1, 3, 320, 320], [1, 56, 2100]):
            raise RuntimeError(f"낙상용 자세 모델이 아닙니다: {path} {shapes}")

    def infer(self, input_tensor: np.ndarray) -> np.ndarray:
        return self.session.run(None, {self.input_name: input_tensor})[0]

    def close(self) -> None:
        self.session = None
