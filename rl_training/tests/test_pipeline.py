"""Comprehensive unit and CUDA integration tests for Mobi World Model + RL pipeline."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np
import pytest
import torch

from rl_training.common.safety_shield import SafetyShield
from rl_training.common.schema import (
    DEPTH_GRID_SIZE,
    STATE_DIM,
    TOTAL_ACTION_DIM,
    CameraPerceptionPacket,
    EmotionInternalState,
    Esp32FacePacket,
    HighLevelIntent,
    MicInteractionPacket,
    PolicyAction,
    RpiBasePacket,
    Stm32BodyPacket,
)
from rl_training.common.state_aggregator import StateAggregator
from rl_training.envs.care_sim_env import CareSimEnv
from rl_training.export.export_onnx import export_storm_onnx
from rl_training.ros2_bridge.care_policy_node import PolicyRuntimeAdapter
from rl_training.scripts.visualize_sim import SimSession, export_sim_gif
from rl_training.world_model.storm import StormActorCritic, StormConfig, StormWorldModel
from rl_training.world_model.tdmpc2 import SafeMPPIPlanner, TDMPC2Config, TDMPC2WorldModel


def test_state_aggregator_async_and_staleness() -> None:
    agg = StateAggregator()
    agg.reset(now_sec=0.0)
    agg.update_camera(CameraPerceptionPacket(stamp=1.0, person_detected=True, rel_dist_m=1.5, bearing_rad=0.2))
    agg.update_stm32(Stm32BodyPacket(stamp=1.2, body_touch=True))
    agg.update_esp32(Esp32FacePacket(stamp=0.1, head_touch=True))

    obs, grid = agg.build_observation(now_sec=1.5)
    assert obs.shape == (STATE_DIM,)
    assert grid.shape == (1, DEPTH_GRID_SIZE, DEPTH_GRID_SIZE)
    assert obs[0] == 1.0  # person_detected
    assert np.isclose(obs[5], 0.05, atol=1e-5)  # cam_age = 0.5s / 10.0
    assert obs[20] == 0.0  # head_touch expired (> 1.0s old)
    assert obs[21] == 1.0  # body_touch active (0.3s old)

    # Without new camera frame at t=6.0s, staleness rises to 5.0 / 10.0 = 0.5
    obs_later, _ = agg.build_observation(now_sec=6.0)
    assert np.isclose(obs_later[5], 0.50, atol=1e-5)


def test_safety_shield_all_priorities_and_slew_limits() -> None:
    shield = SafetyShield()
    agg = StateAggregator()
    agg.reset(0.0)
    agg.update_camera(CameraPerceptionPacket(stamp=1.0, person_detected=True, rel_dist_m=1.4, bearing_rad=0.1))
    agg.update_rpi(RpiBasePacket(stamp=1.0, min_lidar_dist_m=1.2))
    agg.update_mic(MicInteractionPacket(stamp=1.0, is_speaking=False, is_listening=False, since_last_chat_min=5.0))
    agg.update_emotion(EmotionInternalState(stamp=1.0, neck_yaw_rad=1.15, neck_pitch_rad=0.55))

    # Priority 4: Neck clamping & slew-rate limit
    cmd_neck = shield.filter(
        PolicyAction(intent=HighLevelIntent.WAIT, neck_yaw_delta_rad=0.5, neck_pitch_delta_rad=0.5),
        agg,
    )
    assert cmd_neck.neck_yaw_rad <= SafetyShield.NECK_YAW_LIMIT
    assert cmd_neck.neck_pitch_rad <= SafetyShield.NECK_PITCH_MAX

    # Priority 3: Mic busy / cooldown blocks proactive Kanana greeting
    agg.update_mic(MicInteractionPacket(stamp=1.0, is_speaking=True, since_last_chat_min=5.0))
    cmd_mic = shield.filter(PolicyAction(intent=HighLevelIntent.INITIATE_GREETING), agg)
    assert not cmd_mic.trigger_kanana_proactive
    assert "MIC_SPEECH_LOCK_OR_COOLDOWN" in cmd_mic.override_reason

    # Priority 2: RPi LiDAR < 0.50m stops wheels & blocks forward approach
    agg.update_mic(MicInteractionPacket(stamp=1.0, is_speaking=False, since_last_chat_min=5.0))
    agg.update_rpi(RpiBasePacket(stamp=1.0, min_lidar_dist_m=0.35))
    cmd_lidar = shield.filter(PolicyAction(intent=HighLevelIntent.APPROACH_FRONT), agg)
    assert cmd_lidar.stop_wheels is True
    assert cmd_lidar.intent != HighLevelIntent.APPROACH_FRONT
    assert "RPI_LIDAR_MIN_DIST" in cmd_lidar.override_reason

    # Priority 1: Camera YOLO fall overrides normal intent & triggers alert
    agg.update_rpi(RpiBasePacket(stamp=1.0, min_lidar_dist_m=1.2))
    agg.update_camera(CameraPerceptionPacket(stamp=1.0, person_detected=True, fall_prob=0.90, fall_hold_sec=1.0))
    cmd_fall = shield.filter(PolicyAction(intent=HighLevelIntent.INITIATE_GREETING), agg)
    assert cmd_fall.intent == HighLevelIntent.CHECK_FALL_AROUND
    assert cmd_fall.emergency_fall_alert is True
    assert cmd_fall.trigger_kanana_proactive is False
    assert cmd_fall.esp32_expression == "worried"

    # Priority 0: STM32 lift/tilt overrides everything & disables servo torque
    agg.update_stm32(Stm32BodyPacket(stamp=1.0, is_lifted=True, tilt_deg=42.0))
    cmd_stm = shield.filter(PolicyAction(intent=HighLevelIntent.APPROACH_FRONT), agg)
    assert cmd_stm.stop_wheels is True
    assert cmd_stm.servo_torque_enable is False
    assert cmd_stm.esp32_expression == "surprised"
    assert "STM32_LIFT_OR_TILT" in cmd_stm.override_reason


@pytest.mark.parametrize("use_depth_cnn", [False, True])
def test_care_sim_env_modes(use_depth_cnn: bool) -> None:
    env = CareSimEnv(use_depth_cnn=use_depth_cnn, max_steps=20, fall_episode_prob=1.0)
    obs, info = env.reset(seed=7)
    if use_depth_cnn:
        assert isinstance(obs, dict)
        assert obs["state"].shape == (STATE_DIM,)
        assert obs["depth_grid"].shape == (1, DEPTH_GRID_SIZE, DEPTH_GRID_SIZE)
    else:
        assert obs.shape == (STATE_DIM,)
    assert env.get_privileged_state().shape == (16,)

    for _ in range(10):
        obs, reward, term, trunc, info = env.step(env.action_space.sample())
        assert isinstance(reward, float)
        assert not term
        assert "shield_overrides" in info


@pytest.mark.parametrize("use_depth_cnn", [False, True])
def test_storm_cuda_train_and_onnx_export(tmp_path: Path, use_depth_cnn: bool) -> None:
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    cfg = StormConfig(
        use_depth_cnn=use_depth_cnn,
        d_model=64,
        n_layers=2,
        n_heads=4,
        stoch_dims=8,
        stoch_classes=8,
        context_len=8,
        imagination_horizon=4,
    )
    wm = StormWorldModel(cfg).to(device)
    ac = StormActorCritic(cfg).to(device)

    bsz, seq_len = 2, 8
    states = torch.randn(bsz, seq_len, STATE_DIM, device=device)
    prev_acts = torch.zeros(bsz, seq_len, TOTAL_ACTION_DIM, device=device)
    acts = torch.tanh(torch.randn(bsz, seq_len, TOTAL_ACTION_DIM, device=device))
    rews = torch.randn(bsz, seq_len, device=device)
    dones = torch.zeros(bsz, seq_len, device=device)
    depths = torch.rand(bsz, seq_len, 1, DEPTH_GRID_SIZE, DEPTH_GRID_SIZE, device=device) if use_depth_cnn else None

    wm_loss, wm_metrics, h_seq, z_seq, tok_seq = wm.compute_world_model_loss(
        states, prev_acts, acts, rews, dones, depth_grids=depths
    )
    wm_loss.backward()
    assert np.isfinite(wm_metrics["loss/wm_total"])

    actor_loss, critic_loss, ac_metrics = ac.compute_imagination_losses(wm, tok_seq, h_seq, z_seq)
    (actor_loss + critic_loss).backward()
    assert np.isfinite(ac_metrics["loss/actor"])

    ckpt_path = tmp_path / f"storm_{use_depth_cnn}.pt"
    torch.save(
        {
            "storm_config": cfg.__dict__,
            "wm_state_dict": wm.cpu().state_dict(),
            "ac_state_dict": ac.cpu().state_dict(),
        },
        ckpt_path,
    )
    onnx_path = tmp_path / f"storm_{use_depth_cnn}.onnx"
    max_diff = export_storm_onnx(onnx_path, checkpoint_path=ckpt_path)
    assert max_diff < 1e-4

    # Test PolicyRuntimeAdapter + Shadow Mode + RLPD .npz logging
    rlpd_dir = tmp_path / "rlpd_logs"
    adapter = PolicyRuntimeAdapter(onnx_path=onnx_path, shadow_mode=True, log_dir=rlpd_dir)
    adapter.aggregator.update_camera(CameraPerceptionPacket(stamp=0.1, person_detected=True, rel_dist_m=1.8))
    adapter.aggregator.update_rpi(RpiBasePacket(stamp=0.1, min_lidar_dist_m=1.2))
    cmd1 = adapter.step(now_sec=0.1)
    cmd2 = adapter.step(now_sec=0.2)
    assert cmd1.stop_wheels in (True, False)
    assert cmd2.neck_yaw_rad >= -SafetyShield.NECK_YAW_LIMIT

    npz_path = adapter.flush_transitions("test_rlpd.npz")
    assert npz_path is not None and npz_path.exists()
    data = np.load(npz_path)
    assert data["obs"].shape == (1, STATE_DIM)
    assert data["action"].shape == (1, TOTAL_ACTION_DIM)


def test_tdmpc2_safe_mppi_cuda() -> None:
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    cfg = TDMPC2Config(latent_dim=64, mlp_dim=128, horizon=3, num_samples=64, num_iterations=2)
    model = TDMPC2WorldModel(cfg).to(device)
    planner = SafeMPPIPlanner(model)
    state = torch.randn(2, STATE_DIM, device=device)
    action = planner.plan(state)
    assert action.shape == (2, cfg.action_dim)
    assert torch.all(action >= -1.0) and torch.all(action <= 1.0)


def test_care_sim_interactive_hooks_and_render_state() -> None:
    env = CareSimEnv(use_depth_cnn=False, max_steps=100, fall_episode_prob=0.0)
    env.reset(seed=11)

    env.move_elder_to(0.5, 0.5)
    assert abs(env.elder_x - 0.5) < 0.05

    env.trigger_touch(duration_sec=1.5)
    env.step(np.zeros((TOTAL_ACTION_DIM,), dtype=np.float32))
    snap = env.get_render_state()
    assert snap["sensors"]["head_touch"] is True
    assert snap["sensors"]["body_touch"] is True

    # Priority 1: Fall override
    env.trigger_fall()
    env.step(np.zeros((TOTAL_ACTION_DIM,), dtype=np.float32))
    snap_fall = env.get_render_state()
    assert snap_fall["elder"]["falling"] is True
    assert snap_fall["command"]["emergency_fall_alert"] is True
    assert snap_fall["command"]["intent"] == "CHECK_FALL_AROUND"

    # Priority 0: STM32 Lift override
    env.trigger_stm32_lift(duration_sec=2.0)
    env.step(np.zeros((TOTAL_ACTION_DIM,), dtype=np.float32))
    snap_lift = env.get_render_state()
    assert snap_lift["sensors"]["is_lifted"] is True
    assert snap_lift["command"]["servo_torque_enable"] is False
    assert snap_lift["command"]["esp32_expression"] == "surprised"


def test_care_interfaces_v1_qwen_kanana_and_fall_delegation(tmp_path: Path) -> None:
    from rl_training.common.schema import EMOTION_MOODS, ESP32_FACES, classify_utterance_sentiment

    assert STATE_DIM == 52
    assert TOTAL_ACTION_DIM == 11
    assert set(EMOTION_MOODS) == {"neutral", "happy", "excited", "sad", "sulky", "worried"}
    assert classify_utterance_sentiment("모비야 고마워!") > 0
    assert classify_utterance_sentiment("좀 쉴게 조용히 해줘") < 0

    # Export minimal ONNX policy and verify native care_interfaces + scene_context ingestion
    cfg = StormConfig(use_depth_cnn=False, d_model=32, n_layers=1, n_heads=2, stoch_dims=4, stoch_classes=4, context_len=4)
    wm = StormWorldModel(cfg)
    ac = StormActorCritic(cfg)
    ckpt = tmp_path / "mini_v1.pt"
    torch.save({"storm_config": cfg.__dict__, "wm_state_dict": wm.state_dict(), "ac_state_dict": ac.state_dict()}, ckpt)
    onnx_path = tmp_path / "mini_v1.onnx"
    export_storm_onnx(onnx_path, checkpoint_path=ckpt)

    adapter = PolicyRuntimeAdapter(onnx_path=onnx_path, shadow_mode=False, delegate_confirmed_fall=True)
    # 1) Qwen PersonArray + affectionate body stroke -> rich "love" expression & "flap" gesture
    adapter.ingest_person_array(
        now_sec=10.0,
        frame_id="camera_color_optical_frame",
        people=[{"person_id": "grandpa_1", "id_confidence": 0.92, "x": 0.1, "y": 0.0, "z": 1.4, "face_emotion": "happy", "valence": 0.8, "action": "smile"}],
    )
    adapter.aggregator.seed_familiar_room()
    adapter.aggregator.emotion.intimacy = 0.8
    adapter.ingest_touch(now_sec=10.0, part="body", gesture="stroke")
    adapter.ingest_utterance(now_sec=10.0, text="모비야 반가워")
    obs, _ = adapter.aggregator.build_observation(10.0)
    assert obs[30] == 1.0  # Qwen action "smile" one-hot
    assert obs[39] == 1.0  # Touch.STROKE
    assert obs[41] == 1.0  # Positive utterance
    assert obs[44] == 0.0  # Recognized elder (not a stranger)
    cmd_happy = adapter.step(now_sec=10.0)
    assert cmd_happy.esp32_expression in ESP32_FACES
    assert cmd_happy.esp32_expression == "love"
    assert cmd_happy.robot_gesture == "flap"

    # 2) /perception/scene_context (sleepy) -> suppresses proactive greeting & shows sleepy face
    adapter.ingest_scene_context(now_sec=10.5, payload={"person_id": "grandpa_1", "action": "sleepy", "event": "sleeping on sofa"})
    obs_sleep, _ = adapter.aggregator.build_observation(10.5)
    assert obs_sleep[37] == 1.0  # "sleepy" one-hot
    cmd_sleep = adapter.shield.filter(PolicyAction(intent=HighLevelIntent.INITIATE_GREETING), adapter.aggregator)
    assert cmd_sleep.trigger_kanana_proactive is False
    assert cmd_sleep.esp32_expression == "sleepy"
    assert "ELDER_SLEEPY_QUIET" in cmd_sleep.override_reason

    # 3) /perception/scene_context (wave) -> excited mood
    adapter.ingest_scene_context(now_sec=10.7, payload={"person_id": "grandpa_1", "action": "wave", "event": "waving hand"})
    obs_wave, _ = adapter.aggregator.build_observation(10.7)
    assert obs_wave[36] == 1.0  # "wave" one-hot
    cmd_wave = adapter.shield.filter(PolicyAction(intent=HighLevelIntent.APPROACH_FRONT), adapter.aggregator)
    assert cmd_wave.emotion_mood == "excited"

    # 4) FallEvent.CONFIRMED -> yields cleanly to team's fall_response.py (no competing action)
    adapter.ingest_fall_event(now_sec=11.0, level="confirmed", confidence=0.95, person_id="grandpa_1", xyz=(0.0, 0.2, 1.5))
    cmd_fall = adapter.step(now_sec=11.0)
    assert cmd_fall.yielded_to_fall_response is True
    assert cmd_fall.robot_action_type == ""
    assert "YIELD_TO_FALL_RESPONSE" in cmd_fall.override_reason


def test_familiarity_stranger_wm_surprise_and_hesitant_motion(tmp_path: Path) -> None:
    cfg = StormConfig(use_depth_cnn=False, d_model=32, n_layers=1, n_heads=2, stoch_dims=4, stoch_classes=4, context_len=4)
    wm = StormWorldModel(cfg)
    ac = StormActorCritic(cfg)
    ckpt = tmp_path / "mini_caution.pt"
    torch.save({"storm_config": cfg.__dict__, "wm_state_dict": wm.state_dict(), "ac_state_dict": ac.state_dict()}, ckpt)
    onnx_path = tmp_path / "mini_caution.onnx"
    assert export_storm_onnx(onnx_path, checkpoint_path=ckpt) < 1e-4

    adapter = PolicyRuntimeAdapter(onnx_path=onnx_path, shadow_mode=True)
    # 1) Unfamiliar new room (/odom at fresh cell) + 2 strangers -> caution rises & hesitant motion activates
    adapter.ingest_odom_pose(now_sec=1.0, x=2.0, y=2.0)
    assert adapter.aggregator.emotion.env_familiarity < 0.2
    adapter.ingest_person_array(
        now_sec=1.0,
        frame_id="camera_color_optical_frame",
        people=[
            {"person_id": "unknown", "id_confidence": 0.15, "x": 0.0, "y": 0.0, "z": 1.6, "face_emotion": "neutral", "valence": -0.2, "action": "none"},
            {"person_id": "unknown", "id_confidence": 0.10, "x": 0.6, "y": 0.0, "z": 2.1, "face_emotion": "neutral", "valence": 0.0, "action": "none"},
        ],
    )
    obs, _ = adapter.aggregator.build_observation(1.0)
    assert np.isclose(obs[43], 0.5, atol=1e-5)  # 2 people / 4.0
    assert obs[44] == 1.0  # is_stranger

    # Run several ticks so online WM surprise updates and caution rises
    for i in range(10):
        adapter.step(now_sec=1.1 + i * 0.1)
    assert 0.0 <= adapter.aggregator.emotion.wm_surprise <= 1.0
    assert adapter.aggregator.emotion.caution >= 0.60

    # Verify hesitant/cautious locomotion modulation & stranger greeting hold
    adapter.aggregator.emotion.stamp = 1.2  # phase=12 -> hesitation_pause=True
    cmd_wary = adapter.shield.filter(
        PolicyAction(intent=HighLevelIntent.INITIATE_GREETING, motion_speed_scale=0.95),
        adapter.aggregator,
    )
    assert cmd_wary.motion_style == "hesitant"
    assert cmd_wary.speed_scale <= 0.45
    assert cmd_wary.target_dist_m >= 1.75
    assert cmd_wary.hesitation_pause is True
    assert cmd_wary.stop_wheels is True
    assert cmd_wary.robot_gaze == "search"
    assert cmd_wary.robot_gesture == "droop"
    assert cmd_wary.trigger_kanana_proactive is False
    assert "STRANGER_CAUTIOUS_HOLD" in cmd_wary.override_reason

    # 2) Low-intimacy KNOWN person (not a stranger) still elevates caution vs trusted elder comfort buffer
    adapter.aggregator.seed_familiar_room()
    adapter.aggregator.emotion.wm_surprise = 0.0
    adapter.aggregator.emotion.caution = 0.0
    adapter.aggregator.person_memory["acquaintance_01"] = {"intimacy": 0.15, "familiarity": 0.30}
    adapter.ingest_person_array(
        now_sec=3.0,
        frame_id="camera_color_optical_frame",
        people=[{"person_id": "acquaintance_01", "id_confidence": 0.90, "x": 0.0, "y": 0.0, "z": 1.6, "face_emotion": "neutral", "valence": 0.0, "action": "none"}],
    )
    obs_acq, _ = adapter.aggregator.build_observation(3.0)
    assert obs_acq[44] == 0.0  # recognized ID, not unknown stranger
    for i in range(8):
        adapter.step(now_sec=3.1 + i * 0.1)
    assert adapter.aggregator.emotion.caution >= 0.35  # low intimacy still creates wariness

    # 3) Same sudden loud sound produces 4 distinct reactions depending on caution level
    shield = SafetyShield()
    agg = StateAggregator()
    agg.reset(now_sec=0.0)
    agg.seed_familiar_room()
    agg.update_rpi(RpiBasePacket(stamp=5.0, min_lidar_dist_m=1.5))
    agg.record_loud_sound(now_sec=5.0, level=0.95, bearing_rad=0.8)

    # Lv 0 (Calm): curious orient toward sound without panicking
    agg.update_emotion(EmotionInternalState(stamp=5.1, caution=0.10, neck_yaw_rad=0.0))
    cmd_lv0 = shield.filter(PolicyAction(intent=HighLevelIntent.WAIT), agg)
    assert cmd_lv0.startle_reaction == "curious_orient"
    assert cmd_lv0.motion_style == "calm"
    assert cmd_lv0.esp32_expression == "confused"
    assert cmd_lv0.neck_yaw_rad > 0.10  # turned toward +0.8 rad sound
    assert cmd_lv0.intent != HighLevelIntent.SEEK_COVER_OR_COWER

    # Lv 1 (Slightly wary): brief flinch + cautious check
    agg.update_emotion(EmotionInternalState(stamp=5.1, caution=0.40, neck_yaw_rad=0.0))
    cmd_lv1 = shield.filter(PolicyAction(intent=HighLevelIntent.WAIT), agg)
    assert cmd_lv1.startle_reaction == "wary_check"
    assert cmd_lv1.motion_style == "cautious"
    assert cmd_lv1.robot_gesture == "flinch"

    # Lv 2 (High vigilance): startled flinch & frantic retreat to seek cover
    agg.update_emotion(EmotionInternalState(stamp=5.1, caution=0.68, neck_yaw_rad=0.0))
    cmd_lv2 = shield.filter(PolicyAction(intent=HighLevelIntent.WAIT), agg)
    assert cmd_lv2.startle_reaction == "startled_seek_cover"
    assert cmd_lv2.motion_style == "startled_flee"
    assert cmd_lv2.intent == HighLevelIntent.SEEK_COVER_OR_COWER
    assert cmd_lv2.stop_wheels is False
    assert cmd_lv2.robot_gaze == "search"

    # Lv 3 (Extreme fear): cower in place, cover eyes & tremble visibly
    agg.update_emotion(EmotionInternalState(stamp=5.1, caution=0.90, neck_yaw_rad=0.0))
    cmd_lv3 = shield.filter(PolicyAction(intent=HighLevelIntent.WAIT), agg)
    assert cmd_lv3.startle_reaction == "cower_cover_eyes"
    assert cmd_lv3.motion_style == "cowering"
    assert cmd_lv3.stop_wheels is True
    assert cmd_lv3.robot_gesture in ("cover_eyes", "tremble")
    assert cmd_lv3.tremble_intensity >= 0.60
    assert cmd_lv3.esp32_expression == "cry"

    # 4) Verify new CareSimEnv personas (stranger_visit, novel_environment, loud_noise_startle)
    for persona in ("stranger_visit", "novel_environment"):
        env = CareSimEnv(use_depth_cnn=False, max_steps=20)
        obs_p, info_p = env.reset(seed=21, options={"persona": persona})
        assert obs_p.shape == (STATE_DIM,)
        assert info_p["persona"] == persona
        assert info_p["caution"] >= 0.65
        _, _, _, _, info_step = env.step(np.zeros((TOTAL_ACTION_DIM,), dtype=np.float32))
        assert "stranger_cautious_ok" in info_step and "novel_env_safe_ok" in info_step
        snap = env.get_render_state()
        assert snap["command"]["motion_style"] in (
            "cowering", "startled_flee", "hesitant", "cautious", "calm", "eager", "urgent"
        )

    for high_caut in (False, True):
        env_s = CareSimEnv(use_depth_cnn=False, max_steps=30)
        env_s.reset(seed=33, options={"persona": "loud_noise_startle", "high_caution": high_caut})
        env_s.trigger_loud_sound(bearing_rad=0.6, level=0.95)
        obs_s, _, _, _, info_s = env_s.step(np.zeros((TOTAL_ACTION_DIM,), dtype=np.float32))
        assert obs_s[50] == 1.0  # sudden_loud_sound active
        assert "startle_responded_well" in info_s
        snap_s = env_s.get_render_state()
        if high_caut:
            assert snap_s["command"]["startle_reaction"] in ("startled_seek_cover", "cower_cover_eyes")
        else:
            assert snap_s["command"]["startle_reaction"] == "curious_orient"


def test_visualizer_session_and_gif_export(tmp_path: Path) -> None:
    from PIL import Image

    for mode in ("smart_demo", "random", "storm"):
        session = SimSession(policy_mode=mode, seed=5)
        snap = session.step_once()
        assert snap["viewer"]["policy_mode"] == mode
        assert snap["metrics"]["step_count"] == 1

    gif_session = SimSession(policy_mode="smart_demo", seed=9)
    gif_path = tmp_path / "mobi_rollout.gif"
    export_sim_gif(gif_session, gif_path, steps=16, trigger_fall_step=8)
    assert gif_path.exists()
    with Image.open(gif_path) as im:
        assert getattr(im, "n_frames", 1) == 16
