"""State machines — the legal transition matrices (spec: docs/design/mcp.md §1).

Domain rules only; persistence lives elsewhere. Every illegal transition raises
DomainError with guidance toward the legal next step (mcp.md §0: rejections
must tell the agent what to do, not just say no).
"""

from __future__ import annotations

from enum import StrEnum


class TaskStatus(StrEnum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    BLOCKED = "blocked"
    DONE = "done"
    CANCELLED = "cancelled"


class SubtaskStatus(StrEnum):
    TODO = "todo"
    IN_PROGRESS = "in_progress"
    BLOCKED = "blocked"
    DONE = "done"
    CANCELLED = "cancelled"


class Actor(StrEnum):
    HUMAN = "human"
    AGENT = "agent"


class DomainError(Exception):
    """Domain rule violation; code is machine-readable, message guides the caller."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message


TASK_TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.PENDING: frozenset({TaskStatus.IN_PROGRESS, TaskStatus.CANCELLED}),
    TaskStatus.IN_PROGRESS: frozenset(
        {TaskStatus.BLOCKED, TaskStatus.DONE, TaskStatus.CANCELLED}
    ),
    TaskStatus.BLOCKED: frozenset({TaskStatus.IN_PROGRESS, TaskStatus.CANCELLED}),
    TaskStatus.DONE: frozenset(),
    TaskStatus.CANCELLED: frozenset(),
}

SUBTASK_TRANSITIONS: dict[SubtaskStatus, frozenset[SubtaskStatus]] = {
    SubtaskStatus.TODO: frozenset(
        {SubtaskStatus.IN_PROGRESS, SubtaskStatus.DONE, SubtaskStatus.CANCELLED}
    ),
    SubtaskStatus.IN_PROGRESS: frozenset(
        {SubtaskStatus.DONE, SubtaskStatus.BLOCKED, SubtaskStatus.CANCELLED}
    ),
    SubtaskStatus.BLOCKED: frozenset({SubtaskStatus.IN_PROGRESS, SubtaskStatus.CANCELLED}),
    SubtaskStatus.DONE: frozenset(),
    SubtaskStatus.CANCELLED: frozenset(),
}

# R-15: task cancellation is a human-only scheduling decision (agent has no abandon right).
TASK_ACTOR_RULES: dict[tuple[TaskStatus, TaskStatus], frozenset[Actor]] = {
    (TaskStatus.PENDING, TaskStatus.CANCELLED): frozenset({Actor.HUMAN}),
    (TaskStatus.IN_PROGRESS, TaskStatus.CANCELLED): frozenset({Actor.HUMAN}),
    (TaskStatus.BLOCKED, TaskStatus.CANCELLED): frozenset({Actor.HUMAN}),
}


def check_task_transition(current: TaskStatus, target: TaskStatus, actor: Actor) -> None:
    legal = TASK_TRANSITIONS[current]
    if target not in legal:
        allowed = _list_targets(legal)
        raise DomainError(
            "illegal_task_transition",
            f"Illegal task transition {current.value} -> {target.value}. "
            f"From '{current.value}' you can move to: {allowed}.",
        )
    allowed_actors = TASK_ACTOR_RULES.get((current, target))
    if allowed_actors is not None and actor not in allowed_actors:
        who = ", ".join(a.value for a in allowed_actors)
        raise DomainError(
            "actor_not_allowed",
            f"Task transition {current.value} -> {target.value} is restricted to: "
            f"{who} (you are '{actor.value}').",
        )


def check_subtask_transition(current: SubtaskStatus, target: SubtaskStatus) -> None:
    legal = SUBTASK_TRANSITIONS[current]
    if target not in legal:
        allowed = _list_targets(legal)
        raise DomainError(
            "illegal_subtask_transition",
            f"Illegal subtask transition {current.value} -> {target.value}. "
            f"From '{current.value}' you can move to: {allowed}.",
        )


def _list_targets(targets: frozenset) -> str:
    if not targets:
        return "nothing (terminal state)"
    return ", ".join(sorted(t.value for t in targets))
