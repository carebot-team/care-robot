"""PPO baseline training on CareSimEnv (flat 30-dim observation)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import yaml
from stable_baselines3 import PPO
from stable_baselines3.common.vec_env import DummyVecEnv

from rl_training.envs.care_sim_env import CareSimEnv


def train_ppo(
    config_path: Path,
    total_steps: int,
    seed: int,
    log_dir: Path,
    save_path: Path,
) -> Path:
    cfg = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    num_envs = min(int(cfg["hardware"].get("num_envs", 4)), 16)

    def _make_env(rank: int):
        def _init():
            env = CareSimEnv(use_depth_cnn=False, max_steps=160)
            env.reset(seed=seed + rank)
            return env
        return _init

    vec_env = DummyVecEnv([_make_env(i) for i in range(num_envs)])
    n_steps = max(64, 512 // num_envs)
    model = PPO(
        "MlpPolicy",
        vec_env,
        learning_rate=3.0e-4,
        n_steps=n_steps,
        batch_size=64,
        n_epochs=4,
        gamma=0.99,
        gae_lambda=0.95,
        seed=seed,
        tensorboard_log=str(log_dir),
        device="auto",
        verbose=1,
    )
    model.learn(total_timesteps=total_steps)
    save_path.parent.mkdir(parents=True, exist_ok=True)
    model.save(str(save_path))
    vec_env.close()
    print(f"[PPO] Training finished ({total_steps} steps). Saved: {save_path}")
    return save_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Train SB3 PPO baseline on CareSimEnv")
    parser.add_argument("--config", type=Path, default=Path("configs/dev_1660.yaml"))
    parser.add_argument("--total-steps", type=int, default=4096)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--log-dir", type=Path, default=Path("runs/ppo"))
    parser.add_argument("--save-path", type=Path, default=Path("checkpoints/ppo_care_baseline.zip"))
    args = parser.parse_args()
    train_ppo(args.config, args.total_steps, args.seed, args.log_dir, args.save_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
