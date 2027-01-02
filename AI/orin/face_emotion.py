"""
face_emotion.py — 얼굴 표정 점수 (YuNet 얼굴 찾기 + HSEmotion enet_b0_8_va_mtl, ONNX, CPU)
voice_vision_chat.py의 관찰 스레드가 1초마다 부름. 사진은 저장하지 않고 숫자만 돌려줌

analyze(JPEG 바이트) → {"emotion": "기쁨", "prob": 0.46, "valence": +0.51, "arousal": +0.02}
                       얼굴이 없으면 None
  valence(긍정·부정): 웃으면 +, 슬프거나 화나면 − (11/18 테스트에서 확인)
  arousal(흥분): 화남·놀람에서 높음
  ※ 사람마다·각도마다 평소 값이 달라서(무표정 −0.31 / 고개 숙인 무표정 +0.12) 절대값보다 변화로 봐야 함

단독 테스트:  python face_emotion.py 사진.jpg
"""
import os
import sys
import urllib.request
from pathlib import Path

import cv2
import numpy as np

MODEL = "enet_b0_8_va_mtl"
YUNET_URL = ("https://github.com/opencv/opencv_zoo/raw/main/models/"
             "face_detection_yunet/face_detection_yunet_2023mar.onnx")
YUNET_PATH = Path(__file__).with_name("face_detection_yunet_2023mar.onnx")
FACE_SCORE = 0.7          # 얼굴로 볼 최소 점수
MARGIN = 0.15             # 얼굴 상자 바깥으로 15% 더 잘라서 넣기 (fer_compare.py와 같음)
KO = {"Anger": "화남", "Contempt": "경멸", "Disgust": "혐오", "Fear": "두려움",
      "Happiness": "기쁨", "Neutral": "평온", "Sadness": "슬픔", "Surprise": "놀람"}

THREADS = 2               # GPU를 못 쓸 때의 CPU 스레드 수. 코어를 다 쓰면 카메라 영상이 빠진다 (Orin에서 287%까지 씀)

_det = None
_fer = None


def use_gpu(recognizer, model_path):
    """HSEmotion은 CPU로만 켜지므로 같은 모델의 GPU 세션으로 바꾼다. onnxruntime-gpu가 없으면 CPU 스레드를 제한한다.

    MOBI_FACE_DEVICE=cpu면 GPU가 있어도 CPU로 돌린다 (Orin 메모리를 비울 때. 카메라 영상이 빠지지 않는지 함께 본다).
    """
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.intra_op_num_threads = THREADS
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    gpu, providers = "CUDAExecutionProvider", ["CPUExecutionProvider"]
    if os.environ.get("MOBI_FACE_DEVICE") != "cpu" and gpu in ort.get_available_providers():
        # Orin은 GPU와 메모리를 같이 쓰므로 필요한 만큼만 잡는다. 기본값은 두 배씩 늘려 잡는다
        providers.insert(0, (gpu, {"arena_extend_strategy": "kSameAsRequested"}))
    recognizer.ort_session = ort.InferenceSession(model_path, options, providers=providers)
    return "GPU" if recognizer.ort_session.get_providers()[0] == gpu else "CPU"


def _load():
    global _det, _fer
    if _fer is not None:
        return
    if not YUNET_PATH.exists():
        urllib.request.urlretrieve(YUNET_URL, YUNET_PATH)
    from hsemotion_onnx.facial_emotions import HSEmotionRecognizer, get_model_path
    _det = cv2.FaceDetectorYN.create(str(YUNET_PATH), "", (640, 480), FACE_SCORE)
    recognizer = HSEmotionRecognizer(model_name=MODEL)
    print(f"[표정 모델] {use_gpu(recognizer, get_model_path(MODEL))}로 실행", flush=True)
    _fer = recognizer


def _biggest_face(img):
    h, w = img.shape[:2]
    _det.setInputSize((w, h))
    _, faces = _det.detect(img)
    if faces is None or len(faces) == 0:
        return None
    return _cut(img, max(faces, key=lambda f: f[2] * f[3])[:4])   # 제일 큰 얼굴 (가까운 사람)


def _cut(img, box):
    h, w = img.shape[:2]
    x, y, bw, bh = box
    mx, my = bw * MARGIN, bh * MARGIN
    x0, y0 = int(max(0, x - mx)), int(max(0, y - my))
    x1, y1 = int(min(w, x + bw + mx)), int(min(h, y + bh + my))
    if x1 - x0 < 10 or y1 - y0 < 10:
        return None
    return cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2RGB)


def analyze(jpeg_bytes):
    _load()
    img = cv2.imdecode(np.frombuffer(jpeg_bytes, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return None
    return _scores(_biggest_face(img))


def analyze_face(img, box):
    """이미 찾은 얼굴 하나의 표정. img: BGR 그림, box: (x, y, 너비, 높이)"""
    _load()
    return _scores(_cut(img, box))


def _scores(face):
    if face is None:
        return None
    emotion, scores = _fer.predict_emotions(face, logits=False)
    scores = np.asarray(scores).ravel()
    n = len(_fer.idx_to_class)
    v = float(scores[n]) if len(scores) > n else None            # 맨 뒤 두 값 = 긍정·부정, 흥분
    a = float(scores[n + 1]) if len(scores) > n + 1 else None
    probs = {KO.get(_fer.idx_to_class[k], _fer.idx_to_class[k]): float(scores[k]) for k in range(n)}
    return {"emotion": KO.get(emotion, emotion), "prob": float(scores[:n].max()), "valence": v, "arousal": a,
            "probs": probs}


if __name__ == "__main__":
    for p in sys.argv[1:]:
        print(p, analyze(Path(p).read_bytes()))
