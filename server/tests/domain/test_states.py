"""Transition matrices pinned pair-by-pair. Spec: docs/design/mcp.md §1 (R-02/R-16).

Every legal pair must pass with HUMAN actor; every illegal pair must raise
illegal_task_transition / illegal_subtask_transition. Agent-actor restrictions
(cancellation is human-only) are pinned in dedicated tests.
"""

from __future__ import annotations

import pytest

from agtm.domain.states import (
    Actor,
    DomainError,
    SubtaskStatus,
    TaskStatus,
    check_subtask_transition,
    check_task_transition,
)

TASK_LEGAL = {
    (TaskStatus.PENDING, TaskStatus.IN_PROGRESS),
    (TaskStatus.PENDING, TaskStatus.CANCELLED),
    (TaskStatus.IN_PROGRESS, TaskStatus.BLOCKED),
    (TaskStatus.IN_PROGRESS, TaskStatus.DONE),
    (TaskStatus.IN_PROGRESS, TaskStatus.CANCELLED),
    (TaskStatus.BLOCKED, TaskStatus.IN_PROGRESS),
    (TaskStatus.BLOCKED, TaskStatus.CANCELLED),
}

SUBTASK_LEGAL = {
    (SubtaskStatus.TODO, SubtaskStatus.IN_PROGRESS),
    (SubtaskStatus.TODO, SubtaskStatus.DONE),
    (SubtaskStatus.TODO, SubtaskStatus.CANCELLED),
    (SubtaskStatus.IN_PROGRESS, SubtaskStatus.DONE),
    (SubtaskStatus.IN_PROGRESS, SubtaskStatus.BLOCKED),
    (SubtaskStatus.IN_PROGRESS, SubtaskStatus.CANCELLED),
    (SubtaskStatus.BLOCKED, SubtaskStatus.IN_PROGRESS),
    (SubtaskStatus.BLOCKED, SubtaskStatus.CANCELLED),
}

ALL_TASK_PAIRS = [(a, b) for a in TaskStatus for b in TaskStatus if a != b]
ALL_SUBTASK_PAIRS = [(a, b) for a in SubtaskStatus for b in SubtaskStatus if a != b]


@pytest.mark.parametrize("current,target", ALL_TASK_PAIRS)
def test_task_matrix(current: TaskStatus, target: TaskStatus) -> None:
    if (current, target) in TASK_LEGAL:
        check_task_transition(current, target, Actor.HUMAN)
    else:
        with pytest.raises(DomainError) as exc:
            check_task_transition(current, target, Actor.HUMAN)
        assert exc.value.code == "illegal_task_transition"


@pytest.mark.parametrize("current,target", ALL_SUBTASK_PAIRS)
def test_subtask_matrix(current: SubtaskStatus, target: SubtaskStatus) -> None:
    if (current, target) in SUBTASK_LEGAL:
        check_subtask_transition(current, target)
    else:
        with pytest.raises(DomainError) as exc:
            check_subtask_transition(current, target)
        assert exc.value.code == "illegal_subtask_transition"


@pytest.mark.parametrize(
    "current",
    [TaskStatus.PENDING, TaskStatus.IN_PROGRESS, TaskStatus.BLOCKED],
)
def test_task_cancellation_is_human_only(current: TaskStatus) -> None:
    with pytest.raises(DomainError) as exc:
        check_task_transition(current, TaskStatus.CANCELLED, Actor.AGENT)
    assert exc.value.code == "actor_not_allowed"
    check_task_transition(current, TaskStatus.CANCELLED, Actor.HUMAN)


def test_agent_may_start_block_unblock_and_complete() -> None:
    check_task_transition(TaskStatus.PENDING, TaskStatus.IN_PROGRESS, Actor.AGENT)
    check_task_transition(TaskStatus.IN_PROGRESS, TaskStatus.BLOCKED, Actor.AGENT)
    check_task_transition(TaskStatus.BLOCKED, TaskStatus.IN_PROGRESS, Actor.AGENT)
    check_task_transition(TaskStatus.IN_PROGRESS, TaskStatus.DONE, Actor.AGENT)


def test_error_message_guides_next_step() -> None:
    with pytest.raises(DomainError, match="in_progress"):
        check_task_transition(TaskStatus.PENDING, TaskStatus.DONE, Actor.AGENT)


def test_terminal_states_allow_nothing() -> None:
    with pytest.raises(DomainError, match="terminal"):
        check_task_transition(TaskStatus.DONE, TaskStatus.IN_PROGRESS, Actor.HUMAN)
