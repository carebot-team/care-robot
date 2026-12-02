"""TD-MPC2 (SimNorm Decoder-Free Latent Dynamics + Constraint-Aware Safe-MPPI)."""

from __future__ import annotations

from dataclasses import dataclass

import torch
import torch.nn as nn
import torch.nn.functional as F

from rl_training.common.schema import CONT_ACTION_DIM, STATE_DIM


class SimNorm(nn.Module):
    """Simplicial Normalization (L = latent_dim / V groups of softmax)."""

    def __init__(self, simnorm_dim: int = 8) -> None:
        super().__init__()
        self.dim = simnorm_dim

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        shp = x.shape
        x = x.view(*shp[:-1], -1, self.dim)
        x = F.softmax(x, dim=-1)
        return x.view(*shp)


@dataclass
class TDMPC2Config:
    state_dim: int = STATE_DIM
    action_dim: int = CONT_ACTION_DIM
    latent_dim: int = 128
    mlp_dim: int = 256
    horizon: int = 3
    num_samples: int = 128
    num_iterations: int = 3
    num_elites: int = 16
    temperature: float = 0.5
    gamma: float = 0.99
    safety_cost_weight: float = 10.0


class TDMPC2WorldModel(nn.Module):
    """Decoder-free implicit world model with safety cost prediction."""

    def __init__(self, cfg: TDMPC2Config) -> None:
        super().__init__()
        self.cfg = cfg
        if cfg.latent_dim % 8 != 0:
            raise ValueError("latent_dim must be divisible by 8 for SimNorm")

        self.encoder = nn.Sequential(
            nn.Linear(cfg.state_dim, cfg.mlp_dim),
            nn.LayerNorm(cfg.mlp_dim),
            nn.Mish(),
            nn.Linear(cfg.mlp_dim, cfg.latent_dim),
            SimNorm(8),
        )
        self.dynamics = nn.Sequential(
            nn.Linear(cfg.latent_dim + cfg.action_dim, cfg.mlp_dim),
            nn.LayerNorm(cfg.mlp_dim),
            nn.Mish(),
            nn.Linear(cfg.mlp_dim, cfg.latent_dim),
            SimNorm(8),
        )
        self.reward_head = nn.Sequential(
            nn.Linear(cfg.latent_dim + cfg.action_dim, cfg.mlp_dim),
            nn.LayerNorm(cfg.mlp_dim),
            nn.Mish(),
            nn.Linear(cfg.mlp_dim, 1),
        )
        self.cost_head = nn.Sequential(
            nn.Linear(cfg.latent_dim + cfg.action_dim, cfg.mlp_dim),
            nn.LayerNorm(cfg.mlp_dim),
            nn.Mish(),
            nn.Linear(cfg.mlp_dim, 1),
        )
        self.q1 = nn.Sequential(
            nn.Linear(cfg.latent_dim + cfg.action_dim, cfg.mlp_dim),
            nn.LayerNorm(cfg.mlp_dim),
            nn.Mish(),
            nn.Linear(cfg.mlp_dim, 1),
        )
        self.q2 = nn.Sequential(
            nn.Linear(cfg.latent_dim + cfg.action_dim, cfg.mlp_dim),
            nn.LayerNorm(cfg.mlp_dim),
            nn.Mish(),
            nn.Linear(cfg.mlp_dim, 1),
        )
        self.policy_prior = nn.Sequential(
            nn.Linear(cfg.latent_dim, cfg.mlp_dim),
            nn.LayerNorm(cfg.mlp_dim),
            nn.Mish(),
            nn.Linear(cfg.mlp_dim, cfg.action_dim),
        )

    def encode(self, state: torch.Tensor) -> torch.Tensor:
        return self.encoder(state)

    def next(self, z: torch.Tensor, action: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        za = torch.cat([z, action], dim=-1)
        next_z = self.dynamics(za)
        reward = self.reward_head(za).squeeze(-1)
        safety_cost = torch.sigmoid(self.cost_head(za).squeeze(-1))
        return next_z, reward, safety_cost

    def q_value(self, z: torch.Tensor, action: torch.Tensor) -> torch.Tensor:
        za = torch.cat([z, action], dim=-1)
        return torch.minimum(self.q1(za), self.q2(za)).squeeze(-1)

    def pi(self, z: torch.Tensor) -> torch.Tensor:
        return torch.tanh(self.policy_prior(z))


class SafeMPPIPlanner:
    """Constraint-aware MPPI planner over TD-MPC2 latent rollouts."""

    def __init__(self, model: TDMPC2WorldModel) -> None:
        self.model = model
        self.cfg = model.cfg

    @torch.no_grad()
    def plan(self, state: torch.Tensor) -> torch.Tensor:
        """Return safe continuous action of shape (B, action_dim) in [-1, 1]."""
        if state.ndim == 1:
            state = state.unsqueeze(0)
        bsz = state.shape[0]
        device = state.device
        dtype = state.dtype

        z0 = self.model.encode(state)  # (B, L)
        horizon = self.cfg.horizon
        num_samples = self.cfg.num_samples
        act_dim = self.cfg.action_dim
        elites_k = min(self.cfg.num_elites, num_samples)

        mean = torch.zeros(bsz, horizon, act_dim, device=device, dtype=dtype)
        std = torch.full((bsz, horizon, act_dim), 0.5, device=device, dtype=dtype)

        # Warm-start mean using policy prior rollout
        z_pi = z0
        for t in range(horizon):
            a_pi = self.model.pi(z_pi)
            mean[:, t] = a_pi
            z_pi, _, _ = self.model.next(z_pi, a_pi)

        for _ in range(self.cfg.num_iterations):
            eps = torch.randn(bsz, num_samples, horizon, act_dim, device=device, dtype=dtype)
            actions = torch.clamp(mean.unsqueeze(1) + std.unsqueeze(1) * eps, -1.0, 1.0)

            z = z0.unsqueeze(1).expand(bsz, num_samples, -1).reshape(bsz * num_samples, -1)
            total_value = torch.zeros(bsz * num_samples, device=device, dtype=dtype)
            discount = 1.0

            for t in range(horizon):
                a_t = actions[:, :, t, :].reshape(bsz * num_samples, act_dim)
                z, rew, cost = self.model.next(z, a_t)
                total_value = total_value + discount * (rew - self.cfg.safety_cost_weight * cost)
                discount *= self.cfg.gamma

            terminal_a = self.model.pi(z)
            total_value = total_value + discount * self.model.q_value(z, terminal_a)
            total_value = total_value.view(bsz, num_samples)

            elite_vals, elite_idx = torch.topk(total_value, elites_k, dim=-1)
            elite_actions = torch.gather(
                actions, 1, elite_idx.unsqueeze(-1).unsqueeze(-1).expand(-1, -1, horizon, act_dim)
            )
            max_v = elite_vals.max(dim=-1, keepdim=True).values
            weights = torch.exp((elite_vals - max_v) / max(self.cfg.temperature, 1e-3))
            weights = (weights / weights.sum(dim=-1, keepdim=True).clamp_min(1e-6)).unsqueeze(-1).unsqueeze(-1)

            mean = (weights * elite_actions).sum(dim=1)
            std = torch.sqrt((weights * (elite_actions - mean.unsqueeze(1)) ** 2).sum(dim=1).clamp_min(0.05))

        return mean[:, 0, :]
