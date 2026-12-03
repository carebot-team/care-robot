"""Plug-and-Play STORM World Model Runtime Adapter for ROS 2 TurtleBot3 Simulation.

Supports dropping trained STORM checkpoints directly into `models/storm/`:
  1. Custom Python plugin: `models/storm/custom_adapter.py` (highest priority)
  2. TorchScript model: `*.ts`, `*.jit.pt`, or scripted `*.pt`
  3. ONNX model: `*.onnx` (via onnxruntime)
  4. PyTorch checkpoint: `world_model.pth` + `agent.pth` OR single combined `*.pt`/`*.pth`
     - Automatically supports full pickled nn.Module OR STORM state_dict
       (Conv Encoder -> 32x32 Categorical Stochastic Latent -> Causal Transformer -> Policy Head)
"""

from __future__ import annotations

import importlib.util
import os
import sys
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Dict, List, Optional, Tuple

import numpy as np


@dataclass
class StormRuntimeInfo:
    loaded: bool
    backend: str  # "none" | "custom_plugin" | "torchscript" | "onnx" | "storm_pytorch" | "pytorch_module"
    model_path: str
    agent_path: str
    device: str
    message: str


def _ensure_venv_on_path(venv_site_packages: str) -> None:
    if venv_site_packages and os.path.isdir(venv_site_packages):
        if venv_site_packages not in sys.path:
            # Append AFTER system site-packages so rclpy + system numpy stay intact
            sys.path.append(venv_site_packages)


def _discover_checkpoint_files(
    model_dir: str, world_model_file: str, agent_file: str
) -> Tuple[str, str, str]:
    """Auto-discovers custom_adapter.py, world_model, and optional agent checkpoint."""
    custom_plugin = ""
    wm_path = ""
    ag_path = ""

    if world_model_file and world_model_file != "auto":
        wm_path = (
            world_model_file
            if os.path.isabs(world_model_file)
            else os.path.join(model_dir, world_model_file)
        )
    if agent_file and agent_file != "auto":
        ag_path = (
            agent_file
            if os.path.isabs(agent_file)
            else os.path.join(model_dir, agent_file)
        )

    if not os.path.isdir(model_dir):
        return custom_plugin, wm_path, ag_path

    candidate_plugin = os.path.join(model_dir, "custom_adapter.py")
    if os.path.isfile(candidate_plugin):
        custom_plugin = candidate_plugin

    exts = (".pt", ".pth", ".ts", ".onnx")
    files = sorted(
        f for f in os.listdir(model_dir)
        if os.path.isfile(os.path.join(model_dir, f)) and f.lower().endswith(exts)
    )

    if not wm_path and files:
        # Prefer files explicitly named world_model / storm
        preferred = [
            f for f in files
            if any(k in f.lower() for k in ("world", "storm", "model", "ckpt", "checkpoint"))
            and not any(k in f.lower() for k in ("agent", "actor", "policy"))
        ]
        chosen = preferred[0] if preferred else files[0]
        wm_path = os.path.join(model_dir, chosen)

    if not ag_path and files:
        agent_candidates = [
            f for f in files
            if any(k in f.lower() for k in ("agent", "actor", "policy"))
            and os.path.join(model_dir, f) != wm_path
        ]
        if agent_candidates:
            ag_path = os.path.join(model_dir, agent_candidates[0])

    return custom_plugin, wm_path, ag_path


def _build_default_storm_modules(torch: Any, cfg: Dict[str, Any]):
    """Standard STORM (NeurIPS 2023) compatible PyTorch architecture:
    - ImageEncoder (64x64x3 -> 32x32 categorical stochastic latent z_t)
    - Causal Transformer Dynamics (sequence of [z_t, a_t] -> h_t)
    - Actor Policy Head ([z_t, h_t, goal_vec] -> action logits or continuous [v, w])
    """
    nn = torch.nn

    class DefaultStormWorldModel(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            stoch_dim = int(cfg.get("storm_stoch_dim", 32))
            stoch_classes = int(cfg.get("storm_stoch_classes", 32))
            hidden_dim = int(cfg.get("storm_hidden_dim", 512))
            num_layers = int(cfg.get("storm_num_layers", 2))
            num_heads = int(cfg.get("storm_num_heads", 8))
            num_actions = int(cfg.get("storm_num_actions", 5))
            self.stoch_dim = stoch_dim
            self.stoch_classes = stoch_classes
            self.stoch_flat = stoch_dim * stoch_classes
            self.hidden_dim = hidden_dim

            # Standard 64x64 -> 4x4x256 Conv encoder (Dreamer/STORM style)
            self.encoder = nn.Sequential(
                nn.Conv2d(3, 32, kernel_size=4, stride=2, padding=1),
                nn.SiLU(),
                nn.Conv2d(32, 64, kernel_size=4, stride=2, padding=1),
                nn.SiLU(),
                nn.Conv2d(64, 128, kernel_size=4, stride=2, padding=1),
                nn.SiLU(),
                nn.Conv2d(128, 256, kernel_size=4, stride=2, padding=1),
                nn.SiLU(),
                nn.Flatten(),
                nn.Linear(256 * 4 * 4, self.stoch_flat),
            )
            self.stem = nn.Linear(self.stoch_flat + num_actions, hidden_dim)
            enc_layer = nn.TransformerEncoderLayer(
                d_model=hidden_dim,
                nhead=num_heads,
                dim_feedforward=hidden_dim * 2,
                batch_first=True,
                activation="gelu",
            )
            self.storm_transformer = nn.TransformerEncoder(enc_layer, num_layers=num_layers)
            self.action_dim = num_actions

        def encode(self, image: Any) -> Any:
            logits = self.encoder(image).view(-1, self.stoch_dim, self.stoch_classes)
            probs = torch.softmax(logits, dim=-1)
            return probs.flatten(start_dim=1)

        def forward_sequence(self, z_seq: Any, act_seq: Any) -> Any:
            x = torch.cat([z_seq, act_seq], dim=-1)
            h_in = self.stem(x)
            seq_len = h_in.size(1)
            mask = torch.triu(
                torch.ones(seq_len, seq_len, device=h_in.device, dtype=torch.bool), diagonal=1
            )
            h_out = self.storm_transformer(h_in, mask=mask)
            return h_out[:, -1, :]

    class DefaultStormAgent(nn.Module):
        def __init__(self, feat_dim: int, out_dim: int) -> None:
            super().__init__()
            self.actor = nn.Sequential(
                nn.Linear(feat_dim, 512),
                nn.LayerNorm(512),
                nn.SiLU(),
                nn.Linear(512, 256),
                nn.LayerNorm(256),
                nn.SiLU(),
                nn.Linear(256, out_dim),
            )

        def forward(self, feat: Any) -> Any:
            return self.actor(feat)

    wm = DefaultStormWorldModel()
    out_dim = (
        2
        if cfg.get("action_type", "continuous") == "continuous"
        else int(cfg.get("storm_num_actions", 5))
    )
    agent = DefaultStormAgent(wm.stoch_flat + wm.hidden_dim, out_dim)
    return wm, agent


class StormModelAdapter:
    """Unified plug-and-play loader & inference runner for STORM world models."""

    def __init__(self, cfg: Dict[str, Any], logger: Any = None) -> None:
        self.cfg = cfg
        self.logger = logger
        self.torch: Any = None
        self.device_str = "cpu"
        self.backend = "none"
        self.model: Any = None
        self.world_model: Any = None
        self.agent: Any = None
        self.onnx_session: Any = None
        self.custom_runner: Any = None
        self.last_inference_ms = 0.0

        self.ctx_len = int(cfg.get("storm_context_length", 16))
        self.num_actions = int(cfg.get("storm_num_actions", 5))
        self.z_history: Deque[Any] = deque(maxlen=self.ctx_len)
        self.a_history: Deque[Any] = deque(maxlen=self.ctx_len)

        self.info = StormRuntimeInfo(
            loaded=False,
            backend="none",
            model_path="",
            agent_path="",
            device="cpu",
            message="Not initialized",
        )
        self.load()

    def _log_info(self, msg: str) -> None:
        if self.logger is not None:
            self.logger.info(msg)

    def _log_warn(self, msg: str) -> None:
        if self.logger is not None:
            self.logger.warn(msg)

    def reset_context(self) -> None:
        self.z_history.clear()
        self.a_history.clear()
        if self.custom_runner is not None and hasattr(self.custom_runner, "reset"):
            try:
                self.custom_runner.reset()
            except Exception:
                pass

    def load(self) -> StormRuntimeInfo:
        self.reset_context()
        self.backend = "none"
        self.model = None
        self.world_model = None
        self.agent = None
        self.onnx_session = None
        self.custom_runner = None

        model_dir = str(self.cfg.get("model_dir", ""))
        wm_file = str(self.cfg.get("world_model_file", "auto"))
        ag_file = str(self.cfg.get("agent_file", "auto"))
        custom_plugin, wm_path, ag_path = _discover_checkpoint_files(
            model_dir, wm_file, ag_file
        )

        if not custom_plugin and (not wm_path or not os.path.isfile(wm_path)):
            self.info = StormRuntimeInfo(
                loaded=False,
                backend="none",
                model_path=wm_path,
                agent_path=ag_path,
                device="cpu",
                message=(
                    f"STORM 모델 파일 미발견 ({model_dir}). "
                    "내장 벽-인식 A* 제어기 모드로 대기/실행합니다."
                ),
            )
            self._log_info(self.info.message)
            return self.info

        # 1) Custom Python Plugin (models/storm/custom_adapter.py)
        if custom_plugin:
            try:
                _ensure_venv_on_path(str(self.cfg.get("venv_site_packages", "")))
                spec = importlib.util.spec_from_file_location("storm_custom_adapter", custom_plugin)
                if spec is None or spec.loader is None:
                    raise RuntimeError("Failed to create module spec")
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                runner = mod.STORMInference(model_dir=model_dir, config=self.cfg)
                self.custom_runner = runner
                self.backend = "custom_plugin"
                self.info = StormRuntimeInfo(
                    loaded=True,
                    backend="custom_plugin",
                    model_path=custom_plugin,
                    agent_path=ag_path,
                    device=str(getattr(runner, "device", "auto")),
                    message=f"STORM 커스텀 플러그인 로드 완료: {custom_plugin}",
                )
                self._log_info(self.info.message)
                return self.info
            except Exception as e:
                self._log_warn(f"custom_adapter.py 로드 실패 ({e}) -> 일반 체크포인트 로드로 전환합니다.")

        # 2) ONNX Runtime (.onnx)
        if wm_path.lower().endswith(".onnx"):
            try:
                _ensure_venv_on_path(str(self.cfg.get("venv_site_packages", "")))
                import onnxruntime as ort  # type: ignore

                providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
                self.onnx_session = ort.InferenceSession(wm_path, providers=providers)
                self.backend = "onnx"
                self.info = StormRuntimeInfo(
                    loaded=True,
                    backend="onnx",
                    model_path=wm_path,
                    agent_path="",
                    device=str(self.onnx_session.get_providers()[0]),
                    message=f"STORM ONNX 모델 로드 완료: {wm_path}",
                )
                self._log_info(self.info.message)
                return self.info
            except Exception as e:
                self.info = StormRuntimeInfo(
                    loaded=False,
                    backend="none",
                    model_path=wm_path,
                    agent_path="",
                    device="cpu",
                    message=f"ONNX 로드 실패: {e}",
                )
                self._log_warn(self.info.message)
                return self.info

        # 3) PyTorch / TorchScript (.pt, .pth, .ts)
        try:
            _ensure_venv_on_path(str(self.cfg.get("venv_site_packages", "")))
            import torch  # type: ignore

            self.torch = torch
            req_dev = str(self.cfg.get("device", "auto")).lower()
            if req_dev == "auto":
                self.device_str = "cuda" if torch.cuda.is_available() else "cpu"
            else:
                self.device_str = req_dev
        except Exception as e:
            self.info = StormRuntimeInfo(
                loaded=False,
                backend="none",
                model_path=wm_path,
                agent_path=ag_path,
                device="cpu",
                message=f"PyTorch 임포트 실패 ({e}) -> 내장 A* 제어기로 동작합니다.",
            )
            self._log_warn(self.info.message)
            return self.info

        # 3a) Try TorchScript first
        try:
            scripted = self.torch.jit.load(wm_path, map_location=self.device_str)
            scripted.eval()
            self.model = scripted
            self.backend = "torchscript"
            self.info = StormRuntimeInfo(
                loaded=True,
                backend="torchscript",
                model_path=wm_path,
                agent_path=ag_path,
                device=self.device_str,
                message=f"STORM TorchScript 모델 로드 완료: {wm_path} ({self.device_str})",
            )
            self._log_info(self.info.message)
            return self.info
        except Exception:
            pass

        # 3b) Standard PyTorch checkpoint (.pt / .pth)
        try:
            ckpt = self.torch.load(wm_path, map_location=self.device_str, weights_only=False)
            if isinstance(ckpt, self.torch.nn.Module):
                ckpt.eval()
                self.model = ckpt.to(self.device_str)
                self.backend = "pytorch_module"
                self.info = StormRuntimeInfo(
                    loaded=True,
                    backend="pytorch_module",
                    model_path=wm_path,
                    agent_path=ag_path,
                    device=self.device_str,
                    message=f"STORM PyTorch nn.Module 로드 완료: {wm_path} ({self.device_str})",
                )
                self._log_info(self.info.message)
                return self.info

            # Dict / state_dict checkpoint (STORM world_model.pth + optional agent.pth)
            wm, agent = _build_default_storm_modules(self.torch, self.cfg)
            wm_sd = self._extract_sub_state_dict(
                ckpt, ("world_model", "world_model_state_dict", "model_state_dict", "model")
            )
            ag_sd = self._extract_sub_state_dict(
                ckpt, ("agent", "agent_state_dict", "actor", "policy", "policy_state_dict")
            )

            if ag_path and os.path.isfile(ag_path):
                ag_ckpt = self.torch.load(ag_path, map_location=self.device_str, weights_only=False)
                if isinstance(ag_ckpt, self.torch.nn.Module):
                    agent = ag_ckpt
                else:
                    ag_sd = self._extract_sub_state_dict(
                        ag_ckpt, ("agent", "actor", "policy", "state_dict", "model_state_dict")
                    )

            matched_wm = 0
            if isinstance(wm_sd, dict):
                res_wm = wm.load_state_dict(wm_sd, strict=False)
                matched_wm = len(wm.state_dict()) - len(res_wm.missing_keys)
            matched_ag = 0
            if isinstance(ag_sd, dict):
                res_ag = agent.load_state_dict(ag_sd, strict=False)
                matched_ag = len(agent.state_dict()) - len(res_ag.missing_keys)

            wm.to(self.device_str).eval()
            agent.to(self.device_str).eval()
            self.world_model = wm
            self.agent = agent
            self.backend = "storm_pytorch"
            self.info = StormRuntimeInfo(
                loaded=True,
                backend="storm_pytorch",
                model_path=wm_path,
                agent_path=ag_path,
                device=self.device_str,
                message=(
                    f"STORM 체크포인트 로드 완료: {os.path.basename(wm_path)} "
                    f"(WM matched={matched_wm}, Agent matched={matched_ag}, dev={self.device_str})"
                ),
            )
            self._log_info(self.info.message)
            if matched_wm == 0 and matched_ag == 0:
                self._log_warn(
                    "체크포인트 키 이름이 기본 STORM 구조와 다릅니다. "
                    "models/storm/custom_adapter.py를 작성해 정확한 모델 클래스를 연결할 수 있습니다."
                )
            return self.info
        except Exception as e:
            self.info = StormRuntimeInfo(
                loaded=False,
                backend="none",
                model_path=wm_path,
                agent_path=ag_path,
                device=self.device_str,
                message=f"STORM 체크포인트 로드 오류 ({e}) -> 내장 A* 제어기로 동작합니다.",
            )
            self._log_warn(self.info.message)
            return self.info

    @staticmethod
    def _extract_sub_state_dict(ckpt: Any, keys: Tuple[str, ...]) -> Optional[Dict[str, Any]]:
        if not isinstance(ckpt, dict):
            return None
        for k in keys:
            if k in ckpt and isinstance(ckpt[k], dict):
                return ckpt[k]
        # Otherwise treat top-level dict as state_dict if values are tensors
        if ckpt and all(hasattr(v, "shape") for v in ckpt.values()):
            return ckpt
        return None

    def _decode_action(self, raw_out: np.ndarray, max_v: float, max_w: float) -> Tuple[float, float]:
        flat = np.asarray(raw_out, dtype=np.float32).reshape(-1)
        action_type = str(self.cfg.get("action_type", "continuous")).lower()
        if action_type == "discrete" or flat.size > 2:
            idx = int(np.argmax(flat))
            table = list(self.cfg.get("discrete_actions", [0.24, 0.0, 0.04, 0.75, 0.04, -0.75]))
            pairs = [(table[i], table[i + 1]) for i in range(0, len(table) - 1, 2)]
            if not pairs:
                return 0.0, 0.0
            v, w = pairs[idx % len(pairs)]
            return float(np.clip(v, -max_v, max_v)), float(np.clip(w, -max_w, max_w))

        # Continuous [v, w]
        v_raw = float(flat[0]) if flat.size >= 1 else 0.0
        w_raw = float(flat[1]) if flat.size >= 2 else 0.0
        if bool(self.cfg.get("action_scale_normalized", True)):
            # Map [-1, 1] -> linear [0, max_v] (or allow gentle reverse), angular [-max_w, max_w]
            v = float(np.clip(0.5 * (np.tanh(v_raw) + 1.0) * max_v, -0.08, max_v))
            w = float(np.clip(np.tanh(w_raw) * max_w, -max_w, max_w))
        else:
            v = float(np.clip(v_raw, -0.10, max_v))
            w = float(np.clip(w_raw, -max_w, max_w))
        return v, w

    def predict(
        self,
        rgb_64: np.ndarray,
        lidar_bins: np.ndarray,
        goal_vec: np.ndarray,
        max_v: float,
        max_w: float,
        robot_pose: Optional[Tuple[float, float]] = None,
    ) -> Optional[Tuple[float, float]]:
        """Runs one inference step of the loaded STORM model.
        Args:
            rgb_64: float32 (3, H, W) in [0, 1]
            lidar_bins: float32 (N,) in [0, 1]
            goal_vec: float32 (4,) = [dist_norm, sin(angle_err), cos(angle_err), is_fall_alert]
            robot_pose: optional (x, y) world pose for spatial familiarity tracking
        Returns:
            (linear_x, angular_z) or None if no model loaded / error.
        """
        if not self.info.loaded:
            return None

        t0 = time.perf_counter()
        try:
            if self.backend == "custom_plugin" and self.custom_runner is not None:
                obs = {
                    "image": rgb_64,
                    "lidar": lidar_bins,
                    "goal_vec": goal_vec,
                    "max_v": max_v,
                    "max_w": max_w,
                    "robot_pose": robot_pose,
                }
                v, w = self.custom_runner.act(obs)
                self.last_inference_ms = (time.perf_counter() - t0) * 1000.0
                return float(np.clip(v, -0.10, max_v)), float(np.clip(w, -max_w, max_w))

            if self.backend == "onnx" and self.onnx_session is not None:
                inputs = {}
                img_b = rgb_64[None, ...].astype(np.float32)
                vec_b = np.concatenate([lidar_bins, goal_vec])[None, ...].astype(np.float32)
                for inp in self.onnx_session.get_inputs():
                    if len(inp.shape) == 4:
                        inputs[inp.name] = img_b
                    else:
                        inputs[inp.name] = vec_b[:, : inp.shape[-1]] if isinstance(inp.shape[-1], int) else vec_b
                out = self.onnx_session.run(None, inputs)[0]
                self.last_inference_ms = (time.perf_counter() - t0) * 1000.0
                return self._decode_action(out, max_v, max_w)

            torch = self.torch
            with torch.no_grad():
                img_t = torch.from_numpy(rgb_64[None, ...]).to(self.device_str, dtype=torch.float32)
                state_np = np.concatenate([lidar_bins, goal_vec]).astype(np.float32)
                state_t = torch.from_numpy(state_np[None, ...]).to(self.device_str)

                if self.backend in ("torchscript", "pytorch_module") and self.model is not None:
                    try:
                        out = self.model(img_t, state_t)
                    except TypeError:
                        out = self.model(img_t)
                    if isinstance(out, (tuple, list)):
                        out = out[0]
                    raw = out.detach().cpu().numpy()
                    self.last_inference_ms = (time.perf_counter() - t0) * 1000.0
                    return self._decode_action(raw, max_v, max_w)

                if self.backend == "storm_pytorch" and self.world_model is not None and self.agent is not None:
                    z_t = self.world_model.encode(img_t)
                    if not self.a_history:
                        prev_a = torch.zeros((1, self.num_actions), device=self.device_str)
                    else:
                        prev_a = self.a_history[-1]
                    self.z_history.append(z_t)
                    self.a_history.append(prev_a)

                    z_seq = torch.stack(list(self.z_history), dim=1)
                    a_seq = torch.stack(list(self.a_history), dim=1)
                    h_t = self.world_model.forward_sequence(z_seq, a_seq)
                    feat = torch.cat([z_t, h_t], dim=-1)
                    out = self.agent(feat)
                    raw = out.detach().cpu().numpy()

                    # Update action token for next recurrent step
                    next_a = torch.zeros((1, self.num_actions), device=self.device_str)
                    if raw.size >= self.num_actions:
                        next_a[0, int(np.argmax(raw.reshape(-1)[: self.num_actions]))] = 1.0
                    elif raw.size >= 2:
                        next_a[0, 0] = float(raw.reshape(-1)[0])
                        next_a[0, 1] = float(raw.reshape(-1)[1])
                    self.a_history[-1] = next_a

                    self.last_inference_ms = (time.perf_counter() - t0) * 1000.0
                    return self._decode_action(raw, max_v, max_w)
        except Exception as e:
            self._log_warn(f"STORM 추론 오류 ({e}) -> 안전하게 내장 제어기로 폴백합니다.")
            return None
        return None
