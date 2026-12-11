"""Checkpoint brief — structured cognitive snapshot (R-07).

The five fields are the minimum for a new session to cold-start: what the goal
is, where things stand, why decisions were made, what comes next, what is open.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class Brief(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: str = Field(min_length=1)
    current_state: str = Field(min_length=1)
    key_decisions: list[str] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
