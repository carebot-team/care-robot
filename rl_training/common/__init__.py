"""Shared schemas, state aggregation, and safety shield for sim and ROS 2 deployment."""

from rl_training.common.safety_shield import SafetyShield
from rl_training.common.schema import (
    CONT_ACTION_DIM,
    DEPTH_GRID_SIZE,
    NUM_INTENTS,
    STATE_DIM,
    TOTAL_ACTION_DIM,
    CameraPerceptionPacket,
    EmotionInternalState,
    Esp32FacePacket,
    HighLevelIntent,
    MicInteractionPacket,
    PolicyAction,
    RobotCommand,
    RpiBasePacket,
    Stm32BodyPacket,
    decode_raw_action,
)
from rl_training.common.state_aggregator import StateAggregator

__all__ = [
    "CONT_ACTION_DIM",
    "DEPTH_GRID_SIZE",
    "NUM_INTENTS",
    "STATE_DIM",
    "TOTAL_ACTION_DIM",
    "CameraPerceptionPacket",
    "EmotionInternalState",
    "Esp32FacePacket",
    "HighLevelIntent",
    "MicInteractionPacket",
    "PolicyAction",
    "RobotCommand",
    "RpiBasePacket",
    "SafetyShield",
    "StateAggregator",
    "Stm32BodyPacket",
    "decode_raw_action",
]
