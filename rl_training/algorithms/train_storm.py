"""Train STORM World Model + Imagination Actor-Critic on CareSimEnv."""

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

from rl_training.common.schema import DEPTH_GRID_SIZE, STATE_DIM, TOTAL_ACTION_DIM
from rl_training.envs.care_sim_env import CareSimEnv
from rl_training.world_model.storm import StormActorCritic, StormConfig, StormWorldModel


class EpisodeReplayBuffer:
    """Stores complete/in-progress episodes and samples contiguous sequences."""

    def __init__(self, max_episodes: int = 2000, use_depth_cnn: bool = False) -> None:
        self.max_episodes = max_episodes
        self.use_depth_cnn = use_depth_cnn
        self.episodes: list[dict[str, np.ndarray]] = []
        self._curr: dict[str, list] = self._empty_ep()

    def _empty_ep(self) -> dict[str, list]:
        return {"state": [], "depth": [], "prev_action": [], "action": [], "reward": [], "done": []}

    def add_step(
        self,
        obs: np.ndarray | dict[str, np.ndarray],
        prev_action: np.ndarray,
        action: np.ndarray,
        reward: float,
        done: bool,
    ) -> None:
        if isinstance(obs, dict):
            self._curr["state"].append(obs["state"])
            self._curr["depth"].append(obs["depth_grid"])
        else:
            self._curr["state"].append(obs)
        self._curr["prev_action"].append(prev_action)
        self._curr["action"].append(action)
        self._curr["reward"].append(reward)
        self._curr["done"].append(float(done))

        if done:
            self.finish_episode()

    def finish_episode(self) -> None:
        if len(self._curr["state"]) < 2:
            self._curr = self._empty_ep()
            return
        ep = {
            "state": np.asarray(self._curr["state"], dtype=np.float32),
            "prev_action": np.asarray(self._curr["prev_action"], dtype=np.float32),
            "action": np.asarray(self._curr["action"], dtype=np.float32),
            "reward": np.asarray(self._curr["reward"], dtype=np.float32),
            "done": np.asarray(self._curr["done"], dtype=np.float32),
        }
        if self.use_depth_cnn and self._curr["depth"]:
            ep["depth"] = np.asarray(self._curr["depth"], dtype=np.float32)
        self.episodes.append(ep)
        if len(self.episodes) > self.max_episodes:
            self.episodes.pop(0)
        self._curr = self._empty_ep()

    def ready(self, seq_len: int) -> bool:
        return any(len(ep["state"]) >= seq_len for ep in self.episodes)

    def sample(
        self, batch_size: int, seq_len: int, device: torch.device, rng: np.random.Generator
    ) -> dict[str, torch.Tensor]:
        valid = [ep for ep in self.episodes if len(ep["state"]) >= seq_len]
        if not valid:
            raise RuntimeError("No episode long enough for sequence sampling.")

        states = np.zeros((batch_size, seq_len, STATE_DIM), dtype=np.float32)
        prev_acts = np.zeros((batch_size, seq_len, TOTAL_ACTION_DIM), dtype=np.float32)
        acts = np.zeros((batch_size, seq_len, TOTAL_ACTION_DIM), dtype=np.float32)
        rews = np.zeros((batch_size, seq_len), dtype=np.float32)
        dones = np.zeros((batch_size, seq_len), dtype=np.float32)
        depths = (
            np.zeros((batch_size, seq_len, 1, DEPTH_GRID_SIZE, DEPTH_GRID_SIZE), dtype=np.float32)
            if self.use_depth_cnn
            else None
        )

        for b in range(batch_size):
            ep = valid[int(rng.integers(0, len(valid)))]
            max_start = len(ep["state"]) - seq_len
            s0 = int(rng.integers(0, max_start + 1))
            s1 = s0 + seq_len
            states[b] = ep["state"][s0:s1]
            prev_acts[b] = ep["prev_action"][s0:s1]
            acts[b] = ep["action"][s0:s1]
            rews[b] = ep["reward"][s0:s1]
            dones[b] = ep["done"][s0:s1]
            if depths is not None:
                depths[b] = ep["depth"][s0:s1]

        out = {
            "state": torch.from_numpy(states).to(device),
            "prev_action": torch.from_numpy(prev_acts).to(device),
            "action": torch.from_numpy(acts).to(device),
            "reward": torch.from_numpy(rews).to(device),
            "done": torch.from_numpy(dones).to(device),
        }
        if depths is not None:
            out["depth_grid"] = torch.from_numpy(depths).to(device)
        return out


def resolve_amp_dtype(requested_dtype: str, device: torch.device) -> torch.dtype:
    """Resolve native BF16 on Ada/Ampere+ (sm_80+) vs FP16 fallback on Turing (GTX 1660)."""
    if device.type != "cuda":
        return torch.float32
    major, _ = torch.cuda.get_device_capability(device)
    if requested_dtype == "bfloat16":
        if major >= 8:
            return torch.bfloat16
        print(
            f"[AMP] GPU sm_{major}x does not have native BF16 Tensor Cores; falling back to float16.",
            flush=True,
        )
        return torch.float16
    if requested_dtype == "float16":
        return torch.float16
    return torch.float32


def build_storm_config(cfg: dict) -> StormConfig:
    storm_cfg = cfg["storm"]
    obs_cfg = cfg["observation"]
    return StormConfig(
        state_dim=int(obs_cfg.get("state_dim", STATE_DIM)),
        action_dim=TOTAL_ACTION_DIM,
        use_depth_cnn=bool(obs_cfg.get("use_depth_cnn", False)),
        depth_grid_size=int(obs_cfg.get("depth_grid_size", DEPTH_GRID_SIZE)),
        d_model=int(storm_cfg["d_model"]),
        n_layers=int(storm_cfg["n_layers"]),
        n_heads=int(storm_cfg["n_heads"]),
        stoch_dims=int(storm_cfg["stoch_dims"]),
        stoch_classes=int(storm_cfg["stoch_classes"]),
        context_len=int(storm_cfg["context_len"]),
        imagination_horizon=int(storm_cfg["imagination_horizon"]),
        lr_world_model=float(storm_cfg["lr_world_model"]),
        lr_actor_critic=float(storm_cfg["lr_actor_critic"]),
    )


def train(
    config_path: Path,
    total_steps: int,
    seed: int,
    log_dir: Path,
    save_path: Path,
) -> Path:
    raw_cfg = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    hw_cfg = raw_cfg["hardware"]
    storm_yaml = raw_cfg["storm"]

    req_dev = hw_cfg.get("device", "cuda")
    device = torch.device("cuda" if (req_dev == "cuda" and torch.cuda.is_available()) else "cpu")
    amp_dtype = resolve_amp_dtype(hw_cfg.get("amp_dtype", "float16"), device)
    use_amp = device.type == "cuda" and amp_dtype in (torch.float16, torch.bfloat16)

    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)

    storm_cfg = build_storm_config(raw_cfg)
    seq_len = int(storm_yaml["seq_len"])
    batch_size = int(storm_yaml["batch_size"])

    env = CareSimEnv(use_depth_cnn=storm_cfg.use_depth_cnn, max_steps=max(seq_len * 2, 120))
    wm = StormWorldModel(storm_cfg).to(device)
    ac = StormActorCritic(storm_cfg).to(device)

    if bool(hw_cfg.get("torch_compile", False)) and device.type == "cuda":
        major, _ = torch.cuda.get_device_capability(device)
        if major >= 8:
            try:
                wm = torch.compile(wm)  # type: ignore[assignment]
                ac = torch.compile(ac)  # type: ignore[assignment]
            except Exception as exc:  # pragma: no cover
                print(f"[Compile] Skipping torch.compile ({exc})", flush=True)

    wm_opt = torch.optim.AdamW(wm.parameters(), lr=storm_cfg.lr_world_model)
    ac_opt = torch.optim.AdamW(ac.parameters(), lr=storm_cfg.lr_actor_critic)
    scaler = torch.amp.GradScaler("cuda", enabled=(device.type == "cuda" and amp_dtype == torch.float16))

    buffer = EpisodeReplayBuffer(use_depth_cnn=storm_cfg.use_depth_cnn)
    writer = SummaryWriter(log_dir=str(log_dir))

    obs, _ = env.reset(seed=seed)
    ep_reward = 0.0
    ep_count = 0
    prev_action = np.zeros((TOTAL_ACTION_DIM,), dtype=np.float32)
    token_history = torch.zeros(1, storm_cfg.context_len, storm_cfg.d_model, device=device)

    for step in range(1, total_steps + 1):
        with torch.no_grad():
            if isinstance(obs, dict):
                st_t = torch.from_numpy(obs["state"]).unsqueeze(0).to(device)
                dg_t = torch.from_numpy(obs["depth_grid"]).unsqueeze(0).to(device)
            else:
                st_t = torch.from_numpy(obs).unsqueeze(0).to(device)
                dg_t = None
            pa_t = torch.from_numpy(prev_action).unsqueeze(0).to(device)
            post_logits = wm.encode_posterior_logits(st_t, dg_t)
            z_flat, _ = wm.sample_stoch(post_logits, deterministic=False)
            tok = wm.encode_tokens(z_flat, pa_t).unsqueeze(1)
            token_history = torch.cat([token_history[:, 1:, :], tok], dim=1)
            h_t = wm.run_transformer(token_history)[:, -1, :]
            feat = torch.cat([h_t, z_flat], dim=-1)
            act_t, _, _ = ac.sample_action(feat, deterministic=False)
            action = act_t.squeeze(0).cpu().numpy().astype(np.float32)

        # Warmup random exploration early
        if step < seq_len * 2:
            action = env.action_space.sample()

        next_obs, reward, terminated, truncated, info = env.step(action)
        done = terminated or truncated
        buffer.add_step(obs, prev_action, action, reward, done)

        ep_reward += reward
        obs = next_obs
        prev_action = action

        if done:
            ep_count += 1
            writer.add_scalar("reward/episode", ep_reward, step)
            writer.add_scalar("metrics/collision_count", info["total_collisions"], step)
            if info["fall_occurred"]:
                writer.add_scalar("metrics/fall_verify_rate", float(info["fall_verified"]), step)
            obs, _ = env.reset(seed=seed + ep_count)
            ep_reward = 0.0
            prev_action = np.zeros((TOTAL_ACTION_DIM,), dtype=np.float32)
            token_history.zero_()

        if step % 8 == 0 and buffer.ready(seq_len):
            batch = buffer.sample(batch_size, seq_len, device, rng)
            wm_opt.zero_grad(set_to_none=True)
            with torch.amp.autocast(device_type=device.type, dtype=amp_dtype, enabled=use_amp):
                wm_loss, wm_metrics, h_seq, z_seq, tok_seq = wm.compute_world_model_loss(
                    batch["state"],
                    batch["prev_action"],
                    batch["action"],
                    batch["reward"],
                    batch["done"],
                    depth_grids=batch.get("depth_grid"),
                )
            scaler.scale(wm_loss).backward()
            scaler.unscale_(wm_opt)
            torch.nn.utils.clip_grad_norm_(wm.parameters(), 100.0)
            scaler.step(wm_opt)

            ac_opt.zero_grad(set_to_none=True)
            with torch.amp.autocast(device_type=device.type, dtype=amp_dtype, enabled=use_amp):
                actor_loss, critic_loss, ac_metrics = ac.compute_imagination_losses(
                    wm, tok_seq, h_seq, z_seq
                )
                ac_total = actor_loss + critic_loss
            scaler.scale(ac_total).backward()
            scaler.unscale_(ac_opt)
            torch.nn.utils.clip_grad_norm_(ac.parameters(), 100.0)
            scaler.step(ac_opt)
            scaler.update()

            for k, v in {**wm_metrics, **ac_metrics}.items():
                writer.add_scalar(k, v, step)

    save_path.parent.mkdir(parents=True, exist_ok=True)
    # Unwrap compiled modules if torch.compile was applied
    wm_raw = getattr(wm, "_orig_mod", wm)
    ac_raw = getattr(ac, "_orig_mod", ac)
    torch.save(
        {
            "config": raw_cfg,
            "storm_config": storm_cfg.__dict__,
            "wm_state_dict": wm_raw.state_dict(),
            "ac_state_dict": ac_raw.state_dict(),
        },
        save_path,
    )
    writer.close()
    print(f"[STORM] Training finished ({total_steps} steps) on {device} ({amp_dtype}). Saved: {save_path}")
    return save_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Train STORM World Model + Actor-Critic for Mobi")
    parser.add_argument("--config", type=Path, default=Path("configs/dev_1660.yaml"))
    parser.add_argument("--total-steps", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--log-dir", type=Path, default=Path("runs/storm"))
    parser.add_argument("--save-path", type=Path, default=Path("checkpoints/storm_latest.pt"))
    args = parser.parse_args()
    train(args.config, args.total_steps, args.seed, args.log_dir, args.save_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
