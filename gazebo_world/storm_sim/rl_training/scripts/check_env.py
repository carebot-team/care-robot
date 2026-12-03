"""Verify GPU CUDA (FP32/FP16), RL libraries, and mini World-Model ONNX export/runtime."""

from __future__ import annotations

import importlib
import sys
import tempfile
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn


class MiniWorldModelPolicy(nn.Module):
    """Minimal RSSM-style GRU state transition + Actor head for ONNX export verification."""

    def __init__(self, obs_dim: int = 16, deter_dim: int = 32, act_dim: int = 4) -> None:
        super().__init__()
        self.encoder = nn.Sequential(nn.Linear(obs_dim, 32), nn.SiLU())
        self.gru = nn.GRUCell(32 + act_dim, deter_dim)
        self.actor = nn.Sequential(nn.Linear(deter_dim, 32), nn.SiLU(), nn.Linear(32, act_dim))

    def forward(
        self, obs: torch.Tensor, prev_action: torch.Tensor, prev_hidden: torch.Tensor
    ) -> tuple[torch.Tensor, torch.Tensor]:
        feat = self.encoder(obs)
        next_hidden = self.gru(torch.cat([feat, prev_action], dim=-1), prev_hidden)
        action_logits = self.actor(next_hidden)
        return action_logits, next_hidden


def check_cuda() -> None:
    print(f"Python: {sys.version.split()[0]}")
    print(f"PyTorch: {torch.__version__} (CUDA built: {torch.version.cuda})")
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is not available in PyTorch.")

    device = torch.device("cuda:0")
    props = torch.cuda.get_device_properties(device)
    vram_gb = props.total_memory / (1024**3)
    print(f"GPU: {props.name} | sm_{props.major}{props.minor} | VRAM: {vram_gb:.2f} GiB")

    # Actual CUDA tensor computation test (FP32 + FP16) for Turing sm_75 verification
    a_fp32 = torch.randn(512, 512, device=device, dtype=torch.float32)
    b_fp32 = torch.randn(512, 512, device=device, dtype=torch.float32)
    c_fp32 = torch.matmul(a_fp32, b_fp32)

    a_fp16 = a_fp32.half()
    b_fp16 = b_fp32.half()
    c_fp16 = torch.matmul(a_fp16, b_fp16)
    torch.cuda.synchronize()
    print(
        f"CUDA Matmul OK | FP32 mean={c_fp32.mean().item():.4f} | FP16 mean={c_fp16.float().mean().item():.4f}"
    )


def check_imports() -> None:
    modules = [
        "gymnasium",
        "stable_baselines3",
        "numpy",
        "scipy",
        "yaml",
        "einops",
        "tensorboard",
        "onnx",
        "onnxruntime",
    ]
    versions = []
    for name in modules:
        mod = importlib.import_module(name)
        versions.append(f"{name}={getattr(mod, '__version__', 'ok')}")
    print("Libraries OK: " + ", ".join(versions))


def check_onnx_pipeline() -> None:
    import onnxruntime as ort

    model = MiniWorldModelPolicy().eval()
    obs = torch.randn(1, 16, dtype=torch.float32)
    prev_act = torch.zeros(1, 4, dtype=torch.float32)
    prev_h = torch.zeros(1, 32, dtype=torch.float32)

    with torch.no_grad():
        pt_act, pt_h = model(obs, prev_act, prev_h)

    with tempfile.TemporaryDirectory() as tmpdir:
        onnx_path = Path(tmpdir) / "mini_wm_policy.onnx"
        torch.onnx.export(
            model,
            (obs, prev_act, prev_h),
            onnx_path.as_posix(),
            input_names=["obs", "prev_action", "prev_hidden"],
            output_names=["action_logits", "next_hidden"],
            opset_version=17,
            dynamo=False,
        )

        sess = ort.InferenceSession(onnx_path.as_posix(), providers=["CPUExecutionProvider"])
        ort_act, ort_h = sess.run(
            None,
            {
                "obs": obs.numpy(),
                "prev_action": prev_act.numpy(),
                "prev_hidden": prev_h.numpy(),
            },
        )

    max_err_act = float(np.max(np.abs(pt_act.numpy() - ort_act)))
    max_err_h = float(np.max(np.abs(pt_h.numpy() - ort_h)))
    max_err = max(max_err_act, max_err_h)
    print(f"ONNX Export & Runtime OK | max_abs_diff={max_err:.2e}")
    if max_err >= 1e-4:
        raise RuntimeError(f"ONNX output mismatch too large: {max_err}")


def main() -> int:
    check_cuda()
    check_imports()
    check_onnx_pipeline()
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
