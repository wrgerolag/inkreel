"""检查点状态机（纯函数）。draft→generating→preview→revising→locked。"""
from __future__ import annotations

from .models import StepState


class InvalidTransitionError(ValueError):
    pass


TRANSITIONS: dict[StepState, set[StepState]] = {
    StepState.DRAFT: {StepState.GENERATING},
    StepState.GENERATING: {StepState.PREVIEW},
    StepState.PREVIEW: {StepState.REVISING, StepState.LOCKED},
    StepState.REVISING: {StepState.GENERATING},
    StepState.LOCKED: set(),
}


def can_transition(src: StepState, dst: StepState) -> bool:
    return dst in TRANSITIONS.get(src, set())


def transition(src: StepState, dst: StepState) -> StepState:
    if not can_transition(src, dst):
        raise InvalidTransitionError(f"非法状态转移：{src.value} → {dst.value}")
    return dst
