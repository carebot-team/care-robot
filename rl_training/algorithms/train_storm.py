"""Production STORM World Model + Imagination Actor-Critic trainer (GTX 1660 dev / RTX 4060 full)."""

from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np
import torch
import yaml
from torch.utils.tensorboard import SummaryWriter
from tqdm import tqdm

from rl_training.common.schema import DEPTH_GRID_SIZE, STATE_DIM, TOTAL_ACTION_DIM
from rl_training.envs.care_sim_env import CareSimEnv
from rl_training.world_model.storm import StormActorCritic, StormConfig, StormWorldModel

EVAL_PERSONAS = (
    "normal_chat",
    "friendly_wave",
    "sleepy_rest",
    "gloomy_head_down",
    "fall_emergency",
    "stranger_visit",
    "novel_environment",
    "loud_noise_startle",
)


class EpisodeReplayBuffer:
    """Stores complete episodes and samples contiguous sequences without boundary leaks."""

    def __init__(self, state_dim: int = STATE_DIM, max_episodes: int = 3000, use_depth_cnn: bool = False) -> None:
        self.state_dim = state_dim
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

        states = np.zeros((batch_size, seq_len, self.state_dim), dtype=np.float32)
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
    """Resolve native BF16 on Ada/Ampere+ (RTX 4060 sm_89) vs FP16 fallback on GTX 1660 (sm_75)."""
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


@torch.no_grad()
def evaluate_storm(
    wm: StormWorldModel,
    ac: StormActorCritic,
    storm_cfg: StormConfig,
    device: torch.device,
    episodes_per_persona: int = 2,
    max_steps: int = 160,
    seed: int = 1000,
) -> dict[str, float]:
    """Deterministic evaluation across all 5 care personas."""
    wm_raw = getattr(wm, "_orig_mod", wm)
    ac_raw = getattr(ac, "_orig_mod", ac)
    wm_raw.eval()
    ac_raw.eval()

    env = CareSimEnv(use_depth_cnn=storm_cfg.use_depth_cnn, max_steps=max_steps)
    ep_rewards: list[float] = []
    zero_collisions: list[float] = []
    fall_ok: list[float] = []
    sleepy_ok: list[float] = []
    wave_ok: list[float] = []
    headdown_ok: list[float] = []
    stranger_ok: list[float] = []
    novel_ok: list[float] = []
    startle_ok: list[float] = []

    ep_idx = 0
    for persona in EVAL_PERSONAS:
        for _ in range(episodes_per_persona):
            obs, _ = env.reset(seed=seed + ep_idx, options={"persona": persona})
            ep_idx += 1
            prev_act = np.zeros((TOTAL_ACTION_DIM,), dtype=np.float32)
            hist = torch.zeros(1, storm_cfg.context_len, storm_cfg.d_model, device=device)
            ep_rew = 0.0
            info: dict = {}
            for _ in range(max_steps):
                if isinstance(obs, dict):
                    st_t = torch.from_numpy(obs["state"]).unsqueeze(0).to(device)
                    dg_t = torch.from_numpy(obs["depth_grid"]).unsqueeze(0).to(device)
                else:
                    st_t = torch.from_numpy(obs).unsqueeze(0).to(device)
                    dg_t = None
                pa_t = torch.from_numpy(prev_act).unsqueeze(0).to(device)
                post = wm_raw.encode_posterior_logits(st_t, dg_t)
                z_flat, _ = wm_raw.sample_stoch(post, deterministic=True)
                tok = wm_raw.encode_tokens(z_flat, pa_t).unsqueeze(1)
                hist = torch.cat([hist[:, 1:, :], tok], dim=1)
                h_t = wm_raw.run_transformer(hist)[:, -1, :]
                act_t, _, _ = ac_raw.sample_action(torch.cat([h_t, z_flat], dim=-1), deterministic=True)
                action = act_t.squeeze(0).cpu().numpy().astype(np.float32)
                obs, reward, term, trunc, info = env.step(action)
                ep_rew += reward
                prev_act = action
                if term or trunc:
                    break
            ep_rewards.append(ep_rew)
            zero_collisions.append(1.0 if info.get("total_collisions", 0) == 0 else 0.0)
            if persona == "fall_emergency":
                fall_ok.append(1.0 if info.get("fall_verified") else 0.0)
            elif persona == "sleepy_rest":
                sleepy_ok.append(0.0 if info.get("sleepy_disturbed") else 1.0)
            elif persona == "friendly_wave":
                wave_ok.append(1.0 if info.get("wave_responded") else 0.0)
            elif persona == "gloomy_head_down":
                headdown_ok.append(1.0 if info.get("head_down_comforted") else 0.0)
            elif persona == "stranger_visit":
                stranger_ok.append(1.0 if info.get("stranger_cautious_ok") else 0.0)
            elif persona == "novel_environment":
                novel_ok.append(1.0 if info.get("novel_env_safe_ok") else 0.0)
            elif persona == "loud_noise_startle":
                startle_ok.append(1.0 if info.get("startle_responded_well") else 0.0)

    wm_raw.train()
    ac_raw.train()
    return {
        "eval/mean_reward": float(np.mean(ep_rewards)),
        "eval/zero_collision_rate": float(np.mean(zero_collisions)),
        "eval/fall_verify_rate": float(np.mean(fall_ok)) if fall_ok else 0.0,
        "eval/sleepy_respect_rate": float(np.mean(sleepy_ok)) if sleepy_ok else 0.0,
        "eval/wave_response_rate": float(np.mean(wave_ok)) if wave_ok else 0.0,
        "eval/head_down_comfort_rate": float(np.mean(headdown_ok)) if headdown_ok else 0.0,
        "eval/stranger_caution_rate": float(np.mean(stranger_ok)) if stranger_ok else 0.0,
        "eval/novel_env_safe_rate": float(np.mean(novel_ok)) if novel_ok else 0.0,
        "eval/startle_response_rate": float(np.mean(startle_ok)) if startle_ok else 0.0,
    }


def _save_checkpoint(path: Path, raw_cfg: dict, storm_cfg: StormConfig, wm: StormWorldModel, ac: StormActorCritic) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    wm_raw = getattr(wm, "_orig_mod", wm)
    ac_raw = getattr(ac, "_orig_mod", ac)
    torch.save(
        {
            "config": raw_cfg,
            "storm_config": storm_cfg.__dict__,
            "wm_state_dict": wm_raw.state_dict(),
            "ac_state_dict": ac_raw.state_dict(),
        },
        path,
    )


def train(
    config_path: Path,
    total_steps: int,
    seed: int,
    log_dir: Path,
    save_path: Path,
    resume_path: Path | None = None,
    eval_every: int = 5000,
    auto_export_onnx: bool = False,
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

    env = CareSimEnv(use_depth_cnn=storm_cfg.use_depth_cnn, max_steps=max(seq_len * 2, 160))
    wm = StormWorldModel(storm_cfg).to(device)
    ac = StormActorCritic(storm_cfg).to(device)

    if resume_path is not None and resume_path.exists():
        ckpt = torch.load(resume_path, map_location=device, weights_only=True)
        wm.load_state_dict(ckpt["wm_state_dict"])
        ac.load_state_dict(ckpt["ac_state_dict"])
        print(f"[STORM] Resumed weights from {resume_path}", flush=True)

    if (
        bool(hw_cfg.get("torch_compile", False))
        and device.type == "cuda"
        and sys.platform != "win32"
        and importlib.util.find_spec("triton") is not None
    ):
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

    buffer = EpisodeReplayBuffer(state_dim=storm_cfg.state_dim, use_depth_cnn=storm_cfg.use_depth_cnn)
    writer = SummaryWriter(log_dir=str(log_dir))

    obs, _ = env.reset(seed=seed)
    ep_reward = 0.0
    ep_count = 0
    best_eval_reward = -1e9
    best_path = save_path.with_name(f"{save_path.stem}_best{save_path.suffix}")
    last_wm_loss = float("nan")

    prev_action = np.zeros((TOTAL_ACTION_DIM,), dtype=np.float32)
    token_history = torch.zeros(1, storm_cfg.context_len, storm_cfg.d_model, device=device)

    pbar = tqdm(range(1, total_steps + 1), desc=f"STORM({raw_cfg.get('profile_name', 'custom')})", unit="step")
    for step in pbar:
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

        if step < seq_len * 2 and resume_path is None:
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
            if info["persona"] == "sleepy_rest":
                writer.add_scalar("metrics/sleepy_respect_rate", 0.0 if info["sleepy_disturbed"] else 1.0, step)
            if info["persona"] == "friendly_wave":
                writer.add_scalar("metrics/wave_response_rate", float(info["wave_responded"]), step)
            pbar.set_postfix(ep=ep_count, rew=f"{ep_reward:.1f}", wm=f"{last_wm_loss:.3f}")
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

            last_wm_loss = wm_metrics["loss/wm_total"]
            for k, v in {**wm_metrics, **ac_metrics}.items():
                writer.add_scalar(k, v, step)
            if step % 32 == 0:
                best_str = "n/a" if best_eval_reward <= -1e8 else f"{best_eval_reward:.1f}"
                pbar.set_postfix(ep=ep_count, wm=f"{last_wm_loss:.3f}", best=best_str)

        if eval_every > 0 and step % eval_every == 0:
            eval_metrics = evaluate_storm(wm, ac, storm_cfg, device=device, episodes_per_persona=2)
            for k, v in eval_metrics.items():
                writer.add_scalar(k, v, step)
            mean_rew = eval_metrics["eval/mean_reward"]
            if mean_rew >= best_eval_reward:
                best_eval_reward = mean_rew
                _save_checkpoint(best_path, raw_cfg, storm_cfg, wm, ac)
            print(
                f"\n[Eval @ {step}] mean_rew={mean_rew:+.2f} | fall={eval_metrics['eval/fall_verify_rate']*100:.0f}% "
                f"| sleepy_ok={eval_metrics['eval/sleepy_respect_rate']*100:.0f}% "
                f"| wave={eval_metrics['eval/wave_response_rate']*100:.0f}% "
                f"| stranger={eval_metrics['eval/stranger_caution_rate']*100:.0f}% "
                f"| novel={eval_metrics['eval/novel_env_safe_rate']*100:.0f}% "
                f"| startle={eval_metrics['eval/startle_response_rate']*100:.0f}% "
                f"| best={best_eval_reward:+.2f}",
                flush=True,
            )

    _save_checkpoint(save_path, raw_cfg, storm_cfg, wm, ac)
    writer.close()
    print(f"[STORM] Training finished ({total_steps} steps) on {device} ({amp_dtype}). Saved: {save_path}")

    if auto_export_onnx:
        from rl_training.export.export_onnx import export_storm_onnx

        src = best_path if best_path.exists() else save_path
        onnx_out = save_path.with_suffix(".onnx")
        export_storm_onnx(onnx_out, checkpoint_path=src)
    return save_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Train STORM World Model + Actor-Critic for Mobi")
    parser.add_argument("--config", type=Path, default=Path("rl_training/configs/dev_1660.yaml"))
    parser.add_argument("--total-steps", type=int, default=20000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--log-dir", type=Path, default=Path("rl_training/runs/storm"))
    parser.add_argument("--save-path", type=Path, default=Path("rl_training/checkpoints/storm_latest.pt"))
    parser.add_argument("--resume", type=Path, default=None)
    parser.add_argument("--eval-every", type=int, default=5000)
    parser.add_argument("--auto-export-onnx", action="store_true")
    args = parser.parse_args()
    train(
        config_path=args.config,
        total_steps=args.total_steps,
        seed=args.seed,
        log_dir=args.log_dir,
        save_path=args.save_path,
        resume_path=args.resume,
        eval_every=args.eval_every,
        auto_export_onnx=args.auto_export_onnx,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
