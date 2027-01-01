"""OpenCV YuNet + SFace 기반 로컬 얼굴 등록·비교 도구."""
from datetime import datetime
from pathlib import Path
import re
import shutil
import urllib.request

import cv2
import numpy as np


YUNET_URL = (
    "https://github.com/opencv/opencv_zoo/raw/main/models/"
    "face_detection_yunet/face_detection_yunet_2023mar.onnx"
)
SFACE_URL = (
    "https://github.com/opencv/opencv_zoo/raw/main/models/"
    "face_recognition_sface/face_recognition_sface_2021dec.onnx"
)
BASE_DIR = Path(__file__).resolve().parent
YUNET_PATH = BASE_DIR / "face_detection_yunet_2023mar.onnx"
SFACE_PATH = BASE_DIR / "face_recognition_sface_2021dec.onnx"
PROFILE_PATH = BASE_DIR / "face_identity.npz"
PROFILE_DIR = BASE_DIR / "face_profiles"
FACE_SCORE = 0.7
MATCH_THRESHOLD = 0.45       # 임시 기준. 실제 사용자·다른 사람 점수로 최종 조정


def profiles_exist():
    """기존 단일 프로필 또는 새 다중 프로필이 하나라도 있는지 확인."""
    return PROFILE_PATH.exists() or (PROFILE_DIR.exists() and any(PROFILE_DIR.glob("*.npz")))


def _download_if_missing(url, path):
    if path.exists() and path.stat().st_size > 0:
        return
    temp = path.with_suffix(path.suffix + ".part")
    print(f"모델 다운로드 중: {path.name}")
    try:
        urllib.request.urlretrieve(url, temp)
        if temp.stat().st_size == 0:
            raise RuntimeError("다운로드된 모델 파일이 비어 있음")
        temp.replace(path)
    finally:
        if temp.exists():
            temp.unlink()


def _normalize(feature):
    feature = np.asarray(feature, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(feature))
    if norm == 0.0:
        raise ValueError("얼굴 특징 벡터의 길이가 0임")
    return feature / norm


class FaceIdentity:
    def __init__(self, profile_path=PROFILE_PATH, profile_dir=PROFILE_DIR,
                 threshold=MATCH_THRESHOLD):
        _download_if_missing(YUNET_URL, YUNET_PATH)
        _download_if_missing(SFACE_URL, SFACE_PATH)
        self.detector = cv2.FaceDetectorYN.create(
            str(YUNET_PATH), "", (640, 480), FACE_SCORE)
        self.recognizer = cv2.FaceRecognizerSF.create(str(SFACE_PATH), "")
        self.profile_path = Path(profile_path)
        self.profile_dir = Path(profile_dir)
        self.threshold = float(threshold)
        self.profiles = {}
        self.load_profiles()

    @property
    def profile_count(self):
        return len(self.profiles)

    @property
    def name(self):
        """기존 코드 호환용: 프로필이 하나일 때 그 이름을 반환."""
        if len(self.profiles) == 1:
            return next(iter(self.profiles.values()))["name"]
        return f"{len(self.profiles)}명"

    def all_faces(self, image):
        """찾은 얼굴 전부 (큰 얼굴부터)"""
        height, width = image.shape[:2]
        self.detector.setInputSize((width, height))
        _, faces = self.detector.detect(image)
        if faces is None:
            return []
        return sorted(faces, key=lambda face: -float(face[2] * face[3]))

    def _biggest_face(self, image):
        return next(iter(self.all_faces(image)), None)

    def embedding_from_image(self, image):
        face = self._biggest_face(image)
        if face is None:
            return None
        aligned = self.recognizer.alignCrop(image, face)
        return _normalize(self.recognizer.feature(aligned))

    def embedding_from_jpeg(self, jpeg_bytes):
        image = cv2.imdecode(
            np.frombuffer(jpeg_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError("JPEG 이미지를 읽을 수 없음")
        return self.embedding_from_image(image)

    def save_profile(self, embeddings, user_id="user_001", name="사용자"):
        if not embeddings:
            raise ValueError("저장할 얼굴 특징이 없음")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", user_id):
            raise ValueError("user_id는 영문, 숫자, _, -만 사용할 수 있음")
        if user_id in self.profiles:
            raise FileExistsError(f"이미 등록된 user_id: {user_id}")
        reference = _normalize(np.mean(np.stack(embeddings), axis=0))
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        path = self.profile_dir / f"{user_id}.npz"
        np.savez(
            path,
            embedding=reference,
            user_id=np.asarray(user_id),
            name=np.asarray(name),
            samples=np.asarray(len(embeddings), dtype=np.int32),
            created_at=np.asarray(datetime.now().isoformat(timespec="seconds")),
        )
        self.profiles[user_id] = {
            "user_id": user_id, "name": name, "embedding": reference,
            "path": path,
        }
        return path

    def _load_profile_file(self, path, default_user_id):
        with np.load(path, allow_pickle=False) as data:
            user_id = (str(data["user_id"].item())
                       if "user_id" in data.files else default_user_id)
            self.profiles[user_id] = {
                "user_id": user_id,
                "name": str(data["name"].item()),
                "embedding": _normalize(data["embedding"]),
                "path": path,
            }

    def load_profiles(self):
        self.profiles.clear()
        # 기존 단일 프로필은 삭제·변환하지 않고 user_001로 호환해서 읽는다.
        if self.profile_path.exists():
            self._load_profile_file(self.profile_path, "user_001")
        if self.profile_dir.exists():
            for path in sorted(self.profile_dir.glob("*.npz")):
                self._load_profile_file(path, path.stem)

    def has_user_id(self, user_id):
        return user_id in self.profiles

    def list_users(self):
        return [{"user_id": p["user_id"], "name": p["name"]}
                for p in self.profiles.values()]

    def rename_profile(self, user_id, new_name):
        """얼굴 특징은 유지하고 표시 이름만 변경. 원본은 타임스탬프 백업."""
        new_name = str(new_name).strip()
        if user_id not in self.profiles:
            raise KeyError(f"등록되지 않은 user_id: {user_id}")
        if not new_name or len(new_name) > 30:
            raise ValueError("이름은 1~30자로 입력")
        profile = self.profiles[user_id]
        path = Path(profile["path"])
        backup = path.with_name(
            f"{path.name}.bak_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
        shutil.copy2(path, backup)
        with np.load(path, allow_pickle=False) as data:
            values = {key: data[key] for key in data.files}
        values["name"] = np.asarray(new_name)
        temp = path.with_name(path.stem + ".rename_tmp.npz")
        np.savez(temp, **values)
        temp.replace(path)
        profile["name"] = new_name
        return {"user_id": user_id, "name": new_name, "backup": str(backup)}

    def compare_embedding(self, embedding):
        if not self.profiles:
            raise RuntimeError("등록된 얼굴 프로필이 없음")
        normalized = _normalize(embedding)
        best = max(
            self.profiles.values(),
            key=lambda profile: float(np.dot(profile["embedding"], normalized)),
        )
        score = float(np.dot(best["embedding"], normalized))
        return {"user_id": best["user_id"], "name": best["name"], "score": score,
                "matched": score >= self.threshold}

    def compare_jpeg(self, jpeg_bytes):
        embedding = self.embedding_from_jpeg(jpeg_bytes)
        if embedding is None:
            return {"user_id": None, "name": None, "score": None, "matched": False,
                    "reason": "얼굴 없음"}
        return self.compare_embedding(embedding)

