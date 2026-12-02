"""Live 3D Gazebo Harmonic STORM World Model + Imagination Actor-Critic training demo."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np
import torch
import yaml
from torch.utils.tensorboard import SummaryWriter

from rl_training.algorithms.train_storm import (
    EpisodeReplayBuffer,
    build_storm_config,
    resolve_amp_dtype,
)
from rl_training.common.schema import TOTAL_ACTION_DIM
from rl_training.envs.gazebo_care_env import GazeboCareEnv
from rl_training.world_model.storm import StormActorCritic, StormConfig, StormWorldModel


def run_gazebo_storm_training(
    config_path: Path,
    backend: str = "ros2",
    total_steps: int = 1000,
    episode_steps: int = 100,
    seed: int = 42,
    resume_path: Path | None = None,
    log_dir: Path = Path("runs/storm_gazebo"),
    save_path: Path = Path("checkpoints/storm_gazebo.pt"),
    print_every: int = 10,
) -> Path:
    raw_cfg = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    hw_cfg = raw_cfg["hardware"]
    storm_yaml = raw_cfg["storm"]

    device = torch.device("cuda" if (hw_cfg.get("device", "cuda") == "cuda" and torch.cuda.is_available()) else "cpu")
    amp_dtype = resolve_amp_dtype(hw_cfg.get("amp_dtype", "float16"), device)
    use_amp = device.type == "cuda" and amp_dtype in (torch.float16, torch.bfloat16)

    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)

    # GazeboCareEnv uses the 30-dim vector contract for real-time 3D stepping
    storm_cfg = build_storm_config(raw_cfg)
    storm_cfg.use_depth_cnn = False
    seq_len = min(int(storm_yaml["seq_len"]), max(8, episode_steps // 2))
    batch_size = int(storm_yaml["batch_size"])

    wm = StormWorldModel(storm_cfg).to(device)
    ac = StormActorCritic(storm_cfg).to(device)
    if resume_path is not None and resume_path.exists():
        ckpt = torch.load(resume_path, map_location=device, weights_only=True)
        ckpt_cfg = StormConfig(**ckpt["storm_config"])
        if not ckpt_cfg.use_depth_cnn:
            wm = StormWorldModel(ckpt_cfg).to(device)
            ac = StormActorCritic(ckpt_cfg).to(device)
            wm.load_state_dict(ckpt["wm_state_dict"])
            ac.load_state_dict(ckpt["ac_state_dict"])
            storm_cfg = ckpt_cfg
            print(f"[Gazebo-STORM] Resumed weights from {resume_path}", flush=True)

    wm_opt = torch.optim.AdamW(wm.parameters(), lr=storm_cfg.lr_world_model)
    ac_opt = torch.optim.AdamW(ac.parameters(), lr=storm_cfg.lr_actor_critic)
    scaler = torch.amp.GradScaler("cuda", enabled=(device.type == "cuda" and amp_dtype == torch.float16))

    env = GazeboCareEnv(
        backend=backend,
        max_steps=episode_steps,
        fall_episode_prob=0.6,
        step_dt=0.01 if backend == "mock" else 0.1,
    )
    buffer = EpisodeReplayBuffer(use_depth_cnn=False)
    writer = SummaryWriter(log_dir=str(log_dir))

    obs, _ = env.reset(seed=seed)
    prev_action = np.zeros((TOTAL_ACTION_DIM,), dtype=np.float32)
    token_history = torch.zeros(1, storm_cfg.context_len, storm_cfg.d_model, device=device)

    ep_idx = 1
    ep_reward = 0.0
    last_wm_loss = float("nan")
    last_actor_loss = float("nan")

    print(
        f"[Gazebo-STORM] 시작 | backend={backend} | device={device} ({amp_dtype}) | total_steps={total_steps}",
        flush=True,
    )
    try:
        for step in range(1, total_steps + 1):
            with torch.no_grad():
                st_t = torch.from_numpy(obs).unsqueeze(0).to(device)
                pa_t = torch.from_numpy(prev_action).unsqueeze(0).to(device)
                post = wm.encode_posterior_logits(st_t, None)
                z_flat, _ = wm.sample_stoch(post, deterministic=False)
                tok = wm.encode_tokens(z_flat, pa_t).unsqueeze(1)
                token_history = torch.cat([token_history[:, 1:, :], tok], dim=1)
                h_t = wm.run_transformer(token_history)[:, -1, :]
                feat = torch.cat([h_t, z_flat], dim=-1)
                act_t, _, _ = ac.sample_action(feat, deterministic=False)
                action = act_t.squeeze(0).cpu().numpy().astype(np.float32)

            if step < seq_len and resume_path is None:
                action = env.action_space.sample()

            next_obs, reward, terminated, truncated, info = env.step(action)
            done = terminated or truncated
            buffer.add_step(obs, prev_action, action, reward, done)

            ep_reward += reward
            obs = next_obs
            prev_action = action

            if step % 8 == 0 and buffer.ready(seq_len):
                batch = buffer.sample(batch_size, seq_len, device, rng)
                wm_opt.zero_grad(set_to_none=True)
                with torch.amp.autocast(device_type=device.type, dtype=amp_dtype, enabled=use_amp):
                    wm_loss, wm_metrics, h_seq, z_seq, tok_seq = wm.compute_world_model_loss(
                        batch["state"], batch["prev_action"], batch["action"], batch["reward"], batch["done"]
                    )
                scaler.scale(wm_loss).backward()
                scaler.unscale_(wm_opt)
                torch.nn.utils.clip_grad_norm_(wm.parameters(), 100.0)
                scaler.step(wm_opt)

                ac_opt.zero_grad(set_to_none=True)
                with torch.amp.autocast(device_type=device.type, dtype=amp_dtype, enabled=use_amp):
                    actor_loss, critic_loss, ac_metrics = ac.compute_imagination_losses(wm, tok_seq, h_seq, z_seq)
                    ac_total = actor_loss + critic_loss
                scaler.scale(ac_total).backward()
                scaler.unscale_(ac_opt)
                torch.nn.utils.clip_grad_norm_(ac.parameters(), 100.0)
                scaler.step(ac_opt)
                scaler.update()

                last_wm_loss = wm_metrics["loss/wm_total"]
                last_actor_loss = ac_metrics["loss/actor"]
                for k, v in {**wm_metrics, **ac_metrics}.items():
                    writer.add_scalar(k, v, step)

            if step % print_every == 0 or done:
                fall_tag = "낙상확인!" if info["fall_verified"] else ("낙상발생" if info["fall_occurred"] else "평상시")
                shield_tag = info["override_reason"] or "정상"
                print(
                    f"[Ep {ep_idx:02d} | Step {step:04d}] 의도={info['intent']:<21} | 거리={info['elder_dist_m']:.2f}m "
                    f"| 상태={fall_tag:<5} | 보상={reward:+.2f} (누적 {ep_reward:+.1f}) "
                    f"| WM오차={last_wm_loss:.3f} | Actor={last_actor_loss:.3f} | Shield={shield_tag}",
                    flush=True,
                )

            if done:
                writer.add_scalar("reward/episode", ep_reward, step)
                ep_idx += 1
                ep_reward = 0.0
                obs, _ = env.reset(seed=seed + ep_idx)
                prev_action = np.zeros((TOTAL_ACTION_DIM,), dtype=np.float32)
                token_history.zero_()
    finally:
        env.close()

    save_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "config": raw_cfg,
            "storm_config": storm_cfg.__dict__,
            "wm_state_dict": wm.state_dict(),
            "ac_state_dict": ac.state_dict(),
        },
        save_path,
    )
    writer.close()
    print(f"[Gazebo-STORM] 완료! 체크포인트 저장: {save_path}", flush=True)
    return save_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Live 3D Gazebo STORM World Model + RL training demo")
    parser.add_argument("--config", type=Path, default=Path(__file__).resolve().parents[1] / "configs/dev_1660.yaml")
    parser.add_argument("--backend", choices=("ros2", "mock"), default="ros2")
    parser.add_argument("--total-steps", type=int, default=1000)
    parser.add_argument("--episode-steps", type=int, default=100)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--resume", type=Path, default=None)
    parser.add_argument("--log-dir", type=Path, default=Path("runs/storm_gazebo"))
    parser.add_argument("--save-path", type=Path, default=Path("checkpoints/storm_gazebo.pt"))
    parser.add_argument("--print-every", type=int, default=10)
    args = parser.parse_args()
    run_gazebo_storm_training(
        config_path=args.config,
        backend=args.backend,
        total_steps=args.total_steps,
        episode_steps=args.episode_steps,
        seed=args.seed,
        resume_path=args.resume,
        log_dir=args.log_dir,
        save_path=args.save_path,
        print_every=args.print_every,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
