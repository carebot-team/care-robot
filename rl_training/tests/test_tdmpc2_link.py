"""TD-MPC2 in the deployed policy: same result as the training code, and it can be turned off on the robot."""

from pathlib import Path

import numpy as np
import onnxruntime as ort
import pytest
import torch
import yaml

from rl_training.algorithms.train_storm import build_storm_config
from rl_training.common.schema import NUM_INTENTS, TOTAL_ACTION_DIM
from rl_training.export.export_onnx import export_hybrid_onnx, export_storm_onnx
from rl_training.ros2_bridge.care_policy_node import PolicyRuntimeAdapter
from rl_training.world_model.hybrid import HybridStormTDMPC2, build_tdmpc2_config
from rl_training.world_model.storm import StormActorCritic, StormWorldModel
from rl_training.world_model.tdmpc2 import TDMPC2WorldModel

CONFIG = Path(__file__).parents[1] / "configs" / "dev_1660.yaml"


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    torch.manual_seed(0)
    folder = tmp_path_factory.mktemp("hybrid")
    raw = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    storm_cfg, td_cfg = build_storm_config(raw), build_tdmpc2_config(raw)
    wm = StormWorldModel(storm_cfg)
    ckpt = {
        "storm_config": storm_cfg.__dict__,
        "wm_state_dict": wm.state_dict(),
        "ac_state_dict": StormActorCritic(storm_cfg).state_dict(),
    }
    torch.save(ckpt, folder / "storm_only.pt")
    ckpt |= {
        "tdmpc2_config": td_cfg.__dict__,
        "tdmpc2_state_dict": TDMPC2WorldModel(td_cfg).state_dict(),
        "tdmpc2_updates": 100,
    }
    torch.save(ckpt, folder / "hybrid.pt")
    export_hybrid_onnx(folder / "hybrid.onnx", folder / "hybrid.pt")
    export_storm_onnx(folder / "storm.onnx", checkpoint_path=folder / "hybrid.pt")
    return folder


@pytest.mark.parametrize("fall_prob, caution", [(0.0, 0.0), (0.0, 0.9), (0.8, 0.9)])
def test_same_as_training_code(files, fall_prob, caution):
    ckpt = torch.load(files / "hybrid.pt", weights_only=True)
    hybrid, cfg, td_cfg = HybridStormTDMPC2.from_checkpoint(ckpt, torch.device("cpu"))
    hybrid.wm.eval(), hybrid.ac.eval(), hybrid.tdmpc2.eval()
    state = torch.rand(1, cfg.state_dim) * 0.4
    state[0, 8], state[0, 47] = fall_prob, caution
    prev = torch.rand(1, TOTAL_ACTION_DIM) * 2 - 1
    history = torch.randn(1, cfg.context_len, cfg.d_model)
    prior = torch.randn(1, cfg.stoch_dims, cfg.stoch_classes)
    depth = torch.rand(1, 1, 64, 64)
    noise = torch.randn(td_cfg.num_iterations, 1, td_cfg.num_samples, td_cfg.horizon, td_cfg.action_dim)
    plan = hybrid.planner.plan
    hybrid.planner.plan = lambda *args, **kwargs: plan(*args, **kwargs, noise=noise)
    expected = hybrid.act(state, prev, history, prior, depth)

    feed = {"state": state, "prev_action": prev, "token_history": history, "prev_prior_logits": prior,
            "mppi_noise": noise, "mppi_blend": torch.tensor([hybrid.mppi_blend], dtype=torch.float32)}
    if cfg.use_depth_cnn:
        feed["depth_grid"] = depth
    session = ort.InferenceSession(str(files / "hybrid.onnx"))
    action, _, next_prior, _, _ = session.run(None, {k: v.numpy() for k, v in feed.items()})
    np.testing.assert_allclose(action[0], expected.action, atol=1e-3)
    np.testing.assert_allclose(next_prior, expected.next_prior_logits.numpy(), atol=1e-3)


def test_robot_uses_it_and_can_turn_it_off(files):
    half_trained = PolicyRuntimeAdapter(files / "hybrid.onnx")
    assert half_trained.tdmpc2_blend == pytest.approx(0.4)  # 0.80 * 100 / 200 updates
    off = PolicyRuntimeAdapter(files / "hybrid.onnx", tdmpc2_blend=0.0)
    storm = PolicyRuntimeAdapter(files / "storm.onnx")
    assert not storm.has_tdmpc2
    for tick in range(20):
        now = 100.0 + tick * 0.1
        half_trained.step(now), off.step(now), storm.step(now)
        assert np.abs(half_trained.tdmpc2_change).max() > 0.0
        assert np.abs(half_trained.prev_action).max() <= 1.0
        np.testing.assert_allclose(off.prev_action, storm.prev_action, atol=1e-4)
    # only the continuous values are refined, never STORM's choice
    assert set(np.round(half_trained.prev_action[:NUM_INTENTS], 3)) == {-1.0, 1.0}


def test_checkpoint_without_tdmpc2_is_refused(files, tmp_path):
    with pytest.raises(ValueError, match="no TD-MPC2"):
        export_hybrid_onnx(tmp_path / "x.onnx", files / "storm_only.pt")
