#!/usr/bin/env python3
"""YOLO11n-pose TensorRT 엔진의 단일 이미지 추론 테스트.

Jetson Orin의 기존 TensorRT, CUDA Runtime, OpenCV, NumPy만 사용한다.
PyTorch, Ultralytics, PyCUDA는 필요하지 않다.
"""

from __future__ import annotations

import argparse
import ctypes
import time
from pathlib import Path

import cv2
import numpy as np


DEFAULT_ENGINE = Path(
    "/home/jetsonorin/models/yolo11n-pose-320-mixed-fp16.engine"
)
INPUT_SIZE = 320
POSE_CHANNELS = 56
KEYPOINT_COUNT = 17

# COCO 17개 관절 연결 순서(0부터 시작).
SKELETON = (
    (0, 1), (0, 2), (1, 3), (2, 4),
    (0, 5), (0, 6), (5, 6),
    (5, 7), (7, 9), (6, 8), (8, 10),
    (5, 11), (6, 12), (11, 12),
    (11, 13), (13, 15), (12, 14), (14, 16),
)


class CudaRuntime:
    """ctypes로 시스템 CUDA Runtime의 필요한 함수만 사용한다."""

    HOST_TO_DEVICE = 1
    DEVICE_TO_HOST = 2

    def __init__(self) -> None:
        self.lib = ctypes.CDLL("libcudart.so")

        self.lib.cudaGetErrorString.argtypes = [ctypes.c_int]
        self.lib.cudaGetErrorString.restype = ctypes.c_char_p

        self.lib.cudaMalloc.argtypes = [
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_size_t,
        ]
        self.lib.cudaMalloc.restype = ctypes.c_int

        self.lib.cudaFree.argtypes = [ctypes.c_void_p]
        self.lib.cudaFree.restype = ctypes.c_int

        self.lib.cudaMemcpyAsync.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_int,
            ctypes.c_void_p,
        ]
        self.lib.cudaMemcpyAsync.restype = ctypes.c_int

        self.lib.cudaStreamCreate.argtypes = [
            ctypes.POINTER(ctypes.c_void_p)
        ]
        self.lib.cudaStreamCreate.restype = ctypes.c_int

        self.lib.cudaStreamSynchronize.argtypes = [ctypes.c_void_p]
        self.lib.cudaStreamSynchronize.restype = ctypes.c_int

        self.lib.cudaStreamDestroy.argtypes = [ctypes.c_void_p]
        self.lib.cudaStreamDestroy.restype = ctypes.c_int

    def check(self, code: int, operation: str) -> None:
        if code == 0:
            return
        raw_message = self.lib.cudaGetErrorString(code)
        message = raw_message.decode("utf-8") if raw_message else "알 수 없음"
        raise RuntimeError(f"{operation} 실패: {message} (CUDA {code})")

    def malloc(self, size: int) -> ctypes.c_void_p:
        pointer = ctypes.c_void_p()
        self.check(
            self.lib.cudaMalloc(ctypes.byref(pointer), size),
            "cudaMalloc",
        )
        return pointer

    def free(self, pointer: ctypes.c_void_p | None) -> None:
        if pointer and pointer.value:
            self.check(self.lib.cudaFree(pointer), "cudaFree")

    def create_stream(self) -> ctypes.c_void_p:
        stream = ctypes.c_void_p()
        self.check(
            self.lib.cudaStreamCreate(ctypes.byref(stream)),
            "cudaStreamCreate",
        )
        return stream

    def destroy_stream(self, stream: ctypes.c_void_p | None) -> None:
        if stream and stream.value:
            self.check(
                self.lib.cudaStreamDestroy(stream),
                "cudaStreamDestroy",
            )

    def copy_to_device(
        self,
        destination: ctypes.c_void_p,
        source: np.ndarray,
        stream: ctypes.c_void_p,
    ) -> None:
        self.check(
            self.lib.cudaMemcpyAsync(
                destination,
                ctypes.c_void_p(source.ctypes.data),
                source.nbytes,
                self.HOST_TO_DEVICE,
                stream,
            ),
            "cudaMemcpyAsync(H2D)",
        )

    def copy_to_host(
        self,
        destination: np.ndarray,
        source: ctypes.c_void_p,
        stream: ctypes.c_void_p,
    ) -> None:
        self.check(
            self.lib.cudaMemcpyAsync(
                ctypes.c_void_p(destination.ctypes.data),
                source,
                destination.nbytes,
                self.DEVICE_TO_HOST,
                stream,
            ),
            "cudaMemcpyAsync(D2H)",
        )

    def synchronize(self, stream: ctypes.c_void_p) -> None:
        self.check(
            self.lib.cudaStreamSynchronize(stream),
            "cudaStreamSynchronize",
        )


class TensorRTPose:
    """고정 크기 TensorRT Pose 엔진을 로드하고 버퍼를 재사용한다."""

    def __init__(self, engine_path: Path) -> None:
        import tensorrt as trt      # CPU로 돌릴 때(pose_onnx.py)는 불러오지 않는다

        self.cuda = CudaRuntime()
        self.stream: ctypes.c_void_p | None = None
        self.device_input: ctypes.c_void_p | None = None
        self.device_output: ctypes.c_void_p | None = None

        logger = trt.Logger(trt.Logger.WARNING)
        self.runtime = trt.Runtime(logger)

        engine_bytes = engine_path.read_bytes()
        self.engine = self.runtime.deserialize_cuda_engine(engine_bytes)
        if self.engine is None:
            raise RuntimeError(f"TensorRT 엔진 로드 실패: {engine_path}")

        self.context = self.engine.create_execution_context()
        if self.context is None:
            raise RuntimeError("TensorRT execution context 생성 실패")

        input_names: list[str] = []
        output_names: list[str] = []

        for index in range(self.engine.num_io_tensors):
            name = self.engine.get_tensor_name(index)
            mode = self.engine.get_tensor_mode(name)
            if mode == trt.TensorIOMode.INPUT:
                input_names.append(name)
            elif mode == trt.TensorIOMode.OUTPUT:
                output_names.append(name)

        if len(input_names) != 1 or len(output_names) != 1:
            raise RuntimeError(
                "입력 1개·출력 1개 엔진만 지원함: "
                f"inputs={input_names}, outputs={output_names}"
            )

        self.input_name = input_names[0]
        self.output_name = output_names[0]

        self.input_shape = tuple(
            int(value)
            for value in self.engine.get_tensor_shape(self.input_name)
        )
        if any(value < 0 for value in self.input_shape):
            self.input_shape = (1, 3, INPUT_SIZE, INPUT_SIZE)
            if not self.context.set_input_shape(
                self.input_name,
                self.input_shape,
            ):
                raise RuntimeError("TensorRT 입력 shape 설정 실패")

        self.output_shape = tuple(
            int(value)
            for value in self.context.get_tensor_shape(self.output_name)
        )

        input_dtype = np.dtype(
            trt.nptype(self.engine.get_tensor_dtype(self.input_name))
        )
        output_dtype = np.dtype(
            trt.nptype(self.engine.get_tensor_dtype(self.output_name))
        )

        if self.input_shape != (1, 3, INPUT_SIZE, INPUT_SIZE):
            raise RuntimeError(
                f"예상과 다른 입력 shape: {self.input_shape}"
            )
        if self.output_shape != (1, POSE_CHANNELS, 2100):
            raise RuntimeError(
                f"예상과 다른 출력 shape: {self.output_shape}"
            )
        if input_dtype != np.dtype(np.float32):
            raise RuntimeError(f"예상과 다른 입력 dtype: {input_dtype}")
        if output_dtype != np.dtype(np.float32):
            raise RuntimeError(f"예상과 다른 출력 dtype: {output_dtype}")

        self.host_output = np.empty(self.output_shape, dtype=output_dtype)

        try:
            self.stream = self.cuda.create_stream()
            input_bytes = int(np.prod(self.input_shape)) * input_dtype.itemsize
            self.device_input = self.cuda.malloc(input_bytes)
            self.device_output = self.cuda.malloc(self.host_output.nbytes)

            self.context.set_tensor_address(
                self.input_name,
                int(self.device_input.value),
            )
            self.context.set_tensor_address(
                self.output_name,
                int(self.device_output.value),
            )
        except Exception:
            self.close()
            raise

    def infer(self, input_tensor: np.ndarray) -> np.ndarray:
        if input_tensor.shape != self.input_shape:
            raise ValueError(
                f"입력 shape 오류: {input_tensor.shape} != {self.input_shape}"
            )
        if input_tensor.dtype != np.float32:
            raise ValueError(f"입력 dtype 오류: {input_tensor.dtype}")
        if not input_tensor.flags.c_contiguous:
            input_tensor = np.ascontiguousarray(input_tensor)

        assert self.stream is not None
        assert self.device_input is not None
        assert self.device_output is not None

        self.cuda.copy_to_device(
            self.device_input,
            input_tensor,
            self.stream,
        )

        if not self.context.execute_async_v3(
            stream_handle=int(self.stream.value)
        ):
            raise RuntimeError("TensorRT execute_async_v3 실패")

        self.cuda.copy_to_host(
            self.host_output,
            self.device_output,
            self.stream,
        )
        self.cuda.synchronize(self.stream)
        return self.host_output.copy()

    def close(self) -> None:
        # 할당의 역순으로 해제한다.
        self.cuda.free(self.device_output)
        self.device_output = None
        self.cuda.free(self.device_input)
        self.device_input = None
        self.cuda.destroy_stream(self.stream)
        self.stream = None


def letterbox(image: np.ndarray) -> tuple[np.ndarray, float, int, int]:
    """비율을 유지해 320x320으로 맞추고 빈 영역을 회색으로 채운다."""

    height, width = image.shape[:2]
    scale = min(INPUT_SIZE / width, INPUT_SIZE / height)
    resized_width = max(1, round(width * scale))
    resized_height = max(1, round(height * scale))

    resized = cv2.resize(
        image,
        (resized_width, resized_height),
        interpolation=cv2.INTER_LINEAR,
    )

    pad_x = (INPUT_SIZE - resized_width) // 2
    pad_y = (INPUT_SIZE - resized_height) // 2

    canvas = np.full(
        (INPUT_SIZE, INPUT_SIZE, 3),
        114,
        dtype=np.uint8,
    )
    canvas[
        pad_y:pad_y + resized_height,
        pad_x:pad_x + resized_width,
    ] = resized

    rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB)
    tensor = rgb.transpose(2, 0, 1)[None].astype(np.float32) / 255.0
    return np.ascontiguousarray(tensor), scale, pad_x, pad_y


def box_iou(one: np.ndarray, many: np.ndarray) -> np.ndarray:
    """xyxy 형식 박스 하나와 여러 박스의 IoU를 계산한다."""

    top_left = np.maximum(one[:2], many[:, :2])
    bottom_right = np.minimum(one[2:], many[:, 2:])
    size = np.maximum(0.0, bottom_right - top_left)
    intersection = size[:, 0] * size[:, 1]

    one_area = max(0.0, one[2] - one[0]) * max(0.0, one[3] - one[1])
    many_area = np.maximum(0.0, many[:, 2] - many[:, 0]) * np.maximum(
        0.0,
        many[:, 3] - many[:, 1],
    )
    union = one_area + many_area - intersection
    return intersection / np.maximum(union, 1e-7)


def nms(boxes: np.ndarray, scores: np.ndarray, threshold: float) -> list[int]:
    """점수가 높은 박스부터 겹치는 중복 박스를 제거한다."""

    order = np.argsort(scores)[::-1]
    kept: list[int] = []

    while order.size:
        current = int(order[0])
        kept.append(current)
        if order.size == 1:
            break

        remaining = order[1:]
        overlaps = box_iou(boxes[current], boxes[remaining])
        order = remaining[overlaps <= threshold]

    return kept


def decode_pose(
    raw_output: np.ndarray,
    original_shape: tuple[int, int],
    scale: float,
    pad_x: int,
    pad_y: int,
    confidence_threshold: float,
    iou_threshold: float,
) -> list[dict[str, np.ndarray | float]]:
    """YOLO11 Pose 출력에서 사람 박스와 17개 관절을 복원한다."""

    predictions = raw_output[0].T
    scores = predictions[:, 4]
    selected = scores >= confidence_threshold
    predictions = predictions[selected]
    scores = scores[selected]

    if not len(predictions):
        return []

    center_x = predictions[:, 0]
    center_y = predictions[:, 1]
    width = predictions[:, 2]
    height = predictions[:, 3]

    boxes = np.column_stack(
        (
            center_x - width / 2,
            center_y - height / 2,
            center_x + width / 2,
            center_y + height / 2,
        )
    )

    kept = nms(boxes, scores, iou_threshold)
    image_height, image_width = original_shape
    detections: list[dict[str, np.ndarray | float]] = []

    for index in kept:
        box = boxes[index].copy()
        box[[0, 2]] = (box[[0, 2]] - pad_x) / scale
        box[[1, 3]] = (box[[1, 3]] - pad_y) / scale
        box[[0, 2]] = np.clip(box[[0, 2]], 0, image_width - 1)
        box[[1, 3]] = np.clip(box[[1, 3]], 0, image_height - 1)

        keypoints = predictions[index, 5:].reshape(KEYPOINT_COUNT, 3).copy()
        keypoints[:, 0] = (keypoints[:, 0] - pad_x) / scale
        keypoints[:, 1] = (keypoints[:, 1] - pad_y) / scale
        keypoints[:, 0] = np.clip(keypoints[:, 0], 0, image_width - 1)
        keypoints[:, 1] = np.clip(keypoints[:, 1], 0, image_height - 1)

        detections.append(
            {
                "box": box,
                "score": float(scores[index]),
                "keypoints": keypoints,
            }
        )

    return detections


def draw_pose(
    image: np.ndarray,
    detections: list[dict[str, np.ndarray | float]],
    keypoint_threshold: float,
) -> np.ndarray:
    """사람 박스와 관절을 원본 이미지 사본에 그린다."""

    result = image.copy()

    for detection in detections:
        box = np.asarray(detection["box"])
        keypoints = np.asarray(detection["keypoints"])
        score = float(detection["score"])

        x1, y1, x2, y2 = np.rint(box).astype(int)
        cv2.rectangle(result, (x1, y1), (x2, y2), (69, 173, 255), 2)
        cv2.putText(
            result,
            f"person {score:.2f}",
            (x1, max(20, y1 - 8)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (69, 173, 255),
            2,
            cv2.LINE_AA,
        )

        for start, end in SKELETON:
            if (
                keypoints[start, 2] < keypoint_threshold
                or keypoints[end, 2] < keypoint_threshold
            ):
                continue
            start_point = tuple(np.rint(keypoints[start, :2]).astype(int))
            end_point = tuple(np.rint(keypoints[end, :2]).astype(int))
            cv2.line(
                result,
                start_point,
                end_point,
                (83, 214, 126),
                2,
                cv2.LINE_AA,
            )

        for x, y, confidence in keypoints:
            if confidence < keypoint_threshold:
                continue
            cv2.circle(
                result,
                (round(float(x)), round(float(y))),
                3,
                (255, 109, 84),
                -1,
                cv2.LINE_AA,
            )

    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="YOLO11n-pose TensorRT 단일 이미지 테스트"
    )
    parser.add_argument(
        "--engine",
        type=Path,
        default=DEFAULT_ENGINE,
        help=f"TensorRT 엔진 경로 (기본값: {DEFAULT_ENGINE})",
    )
    parser.add_argument(
        "--image",
        type=Path,
        required=True,
        help="입력 JPEG/PNG 경로",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="결과 이미지 경로 (생략하면 입력 이름 뒤에 _pose 추가)",
    )
    parser.add_argument("--conf", type=float, default=0.25)
    parser.add_argument("--iou", type=float, default=0.45)
    parser.add_argument("--keypoint-conf", type=float, default=0.25)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--runs", type=int, default=20)
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if not args.engine.is_file():
        raise FileNotFoundError(f"엔진 파일 없음: {args.engine}")
    if not args.image.is_file():
        raise FileNotFoundError(f"입력 이미지 없음: {args.image}")
    if args.warmup < 0:
        raise ValueError("--warmup은 0 이상이어야 함")
    if args.runs < 1:
        raise ValueError("--runs는 1 이상이어야 함")

    output_path = args.output or args.image.with_name(
        f"{args.image.stem}_pose{args.image.suffix}"
    )
    if output_path.exists():
        raise FileExistsError(f"결과 파일이 이미 있음: {output_path}")

    image = cv2.imread(str(args.image), cv2.IMREAD_COLOR)
    if image is None:
        raise RuntimeError(f"이미지 읽기 실패: {args.image}")

    input_tensor, scale, pad_x, pad_y = letterbox(image)

    started = time.perf_counter()
    pose = TensorRTPose(args.engine)
    load_seconds = time.perf_counter() - started

    try:
        for _ in range(args.warmup):
            pose.infer(input_tensor)

        elapsed: list[float] = []
        raw_output: np.ndarray | None = None

        for _ in range(args.runs):
            started = time.perf_counter()
            raw_output = pose.infer(input_tensor)
            elapsed.append(time.perf_counter() - started)

        assert raw_output is not None
        detections = decode_pose(
            raw_output,
            image.shape[:2],
            scale,
            pad_x,
            pad_y,
            args.conf,
            args.iou,
        )
        result = draw_pose(image, detections, args.keypoint_conf)

        if not cv2.imwrite(str(output_path), result):
            raise RuntimeError(f"결과 이미지 저장 실패: {output_path}")

        average_ms = float(np.mean(elapsed) * 1000.0)
        percentile_95_ms = float(np.percentile(elapsed, 95) * 1000.0)

        print(f"엔진: {args.engine}")
        print(f"입력: {args.image}")
        print(f"출력: {output_path}")
        print(f"감지된 사람: {len(detections)}명")
        print(f"엔진 준비 시간: {load_seconds:.3f}s")
        print(f"평균 추론 시간: {average_ms:.3f}ms")
        print(f"95% 추론 시간: {percentile_95_ms:.3f}ms")
        print(f"이론상 최대 처리량: {1000.0 / average_ms:.1f} FPS")
    finally:
        pose.close()


if __name__ == "__main__":
    main()
