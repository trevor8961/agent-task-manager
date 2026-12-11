"""Service layer behavior: one transaction per call, takeover gate, protocol moments.

Covers: create_task guardrails, start/attach session semantics, gate arming/release,
checkpoint supersede chain + pointer, five-in-one complete_subtask, plan evolution,
block/unblock, complete_task preconditions, human-only cancel, faulty/reference ops.
"""

from __future__ import annotations

import pytest

from agtm import service
from agtm.domain.brief import Brief
from agtm.domain.states import Actor, DomainError


def make_brief(**over) -> Brief:
    base = dict(
        goal="ship login fix",
        current_state="mutex scope found",
        key_decisions=["use lock, not retry"],
        next_steps=["write regression test"],
        open_questions=[],
    )
    base.update(over)
    return Brief(**base)


def ctx(uid: bytes, session: str | None = None, kind: Actor = Actor.AGENT) -> service.CallCtx:
    return service.CallCtx(user_id=uid, type=kind, session_id=session)


async def fresh_task(db) -> tuple[bytes, bytes]:
    uid = await db.seed_user()
    tid = await service.create_task(db.conn, ctx(uid), "Fix login race")
    return uid, tid


async def started_task(db, session="s1") -> tuple[bytes, bytes]:
    uid, tid = await fresh_task(db)
    await service.start_task(db.conn, tid, session, "/tmp/wd", ctx(uid, session))
    return uid, tid


# ---------- create_task ----------


async def test_create_task_defaults_and_event(db) -> None:
    uid = await db.seed_user()
    tid = await service.create_task(db.conn, ctx(uid), "T1")
    row = await db.fetchone("SELECT status, priority FROM tasks WHERE id = %s", (tid,))
    assert row == ("pending", 2)
    ev = await db.fetchone(
        "SELECT event_type, actor_type FROM events WHERE task_id = %s", (tid,)
    )
    assert ev == ("task_created", "agent")


async def test_create_task_rejects_unknown_tags(db) -> None:
    uid = await db.seed_user()
    await db.seed_tag("api")
    with pytest.raises(DomainError) as exc:
        await service.create_task(db.conn, ctx(uid), "T1", tags=["api", "nope", "gone"])
    assert exc.value.code == "unknown_tags"
    assert "nope" in exc.value.message and "gone" in exc.value.message


async def test_create_task_attaches_existing_tags(db) -> None:
    uid = await db.seed_user()
    tag_id = await db.seed_tag("api")
    tid = await service.create_task(db.conn, ctx(uid), "T1", tags=["api"])
    assert await db.count("task_tags", "task_id = %s AND tag_id = %s", (tid, tag_id)) == 1


# ---------- start / attach ----------


async def test_start_task_happy_path(db) -> None:
    uid, tid = await fresh_task(db)
    await service.start_task(db.conn, tid, "s1", "/tmp/wd", ctx(uid, "s1"))
    task = await db.fetchone("SELECT status, started_at FROM tasks WHERE id = %s", (tid,))
    assert task[0] == "in_progress" and task[1] is not None
    assert await db.count("sessions", "task_id = %s AND session_id = %s", (tid, "s1")) == 1
    types = [
        r[0]
        for r in await db.fetchall(
            "SELECT event_type FROM events WHERE task_id = %s ORDER BY created_at",
            (tid,),
        )
    ]
    assert types == ["task_created", "task_started", "session_attached"]


async def test_start_task_idempotent_same_session(db) -> None:
    uid, tid = await started_task(db, "s1")
    await service.start_task(db.conn, tid, "s1", "/tmp/wd", ctx(uid, "s1"))
    assert await db.count("sessions", "task_id = %s", (tid,)) == 1


async def test_start_task_second_session_redirects_to_attach(db) -> None:
    uid, tid = await started_task(db, "s1")
    with pytest.raises(DomainError) as exc:
        await service.start_task(db.conn, tid, "s2", "/tmp/wd", ctx(uid, "s2"))
    assert exc.value.code == "session_conflict"
    assert "attach_session" in exc.value.message


async def test_attach_marks_previous_session_replaced(db) -> None:
    uid, tid = await started_task(db, "s1")
    await service.checkpoint_task(
        db.conn, tid, make_brief(), "milestone", ctx(uid, "s1")
    )
    await service.attach_session(db.conn, tid, "s2", "/tmp/wd", ctx(uid, "s2"))
    old = await db.fetchone(
        "SELECT status, ended_at FROM sessions WHERE task_id = %s AND session_id = %s",
        (tid, "s1"),
    )
    assert old[0] == "replaced" and old[1] is not None
    new = await db.fetchone(
        "SELECT status FROM sessions WHERE task_id = %s AND session_id = %s", (tid, "s2")
    )
    assert new[0] == "active"


async def test_attach_duplicate_idempotent(db) -> None:
    uid, tid = await started_task(db, "s1")
    await service.attach_session(db.conn, tid, "s1", "/tmp/wd", ctx(uid, "s1"))
    assert await db.count("sessions", "task_id = %s", (tid,)) == 1


# ---------- takeover gate (R-09) ----------


async def test_gate_blocks_writes_until_takeover_checkpoint(db) -> None:
    uid, tid = await started_task(db, "s1")
    await service.checkpoint_task(
        db.conn, tid, make_brief(), "milestone", ctx(uid, "s1")
    )
    await service.plan_task(
        db.conn, tid, [service.PlanItem(op="add", title="step")],
        make_brief(), ctx(uid, "s1"),
    )
    sid = await db.fetchone("SELECT id FROM subtasks WHERE task_id = %s", (tid,))
    await service.attach_session(db.conn, tid, "s2", "/tmp/wd", ctx(uid, "s2"))

    with pytest.raises(DomainError) as exc:
        await service.complete_subtask(db.conn, tid, sid[0], make_brief(), ctx(uid, "s2"))
    assert exc.value.code == "takeover_pending"

    with pytest.raises(DomainError, match="takeover"):
        await service.checkpoint_task(
            db.conn, tid, make_brief(), "milestone", ctx(uid, "s2")
        )

    await service.checkpoint_task(
        db.conn, tid, make_brief(), "takeover", ctx(uid, "s2")
    )
    await service.complete_subtask(db.conn, tid, sid[0], make_brief(), ctx(uid, "s2"))
    row = await db.fetchone("SELECT status FROM subtasks WHERE id = %s", (sid[0],))
    assert row[0] == "done"


async def test_gate_not_armed_on_fresh_task(db) -> None:
    uid, tid = await started_task(db, "s1")
    await service.plan_task(
        db.conn, tid, [service.PlanItem(op="add", title="step")],
        make_brief(), ctx(uid, "s1"),
    )
    sid = await db.fetchone("SELECT id FROM subtasks WHERE task_id = %s", (tid,))
    await service.complete_subtask(db.conn, tid, sid[0], make_brief(), ctx(uid, "s1"))
    row = await db.fetchone("SELECT status FROM subtasks WHERE id = %s", (sid[0],))
    assert row[0] == "done"


async def test_write_requires_attached_session(db) -> None:
    uid, tid = await started_task(db, "s1")
    with pytest.raises(DomainError) as exc:
        await service.block_task(db.conn, tid, "waiting", ctx(uid, "s-ghost"))
    assert exc.value.code == "not_attached"


# ---------- checkpoints ----------


async def test_checkpoint_supersedes_current_and_moves_pointer(db) -> None:
    uid, tid = await started_task(db, "s1")
    c1 = await service.checkpoint_task(
        db.conn, tid, make_brief(), "milestone", ctx(uid, "s1")
    )
    c2 = await service.checkpoint_task(
        db.conn, tid, make_brief(), "milestone", ctx(uid, "s1")
    )
    assert c1 != c2
    r1 = await db.fetchone("SELECT status FROM checkpoints WHERE id = %s", (c1,))
    r2 = await db.fetchone("SELECT status FROM checkpoints WHERE id = %s", (c2,))
    assert r1[0] == "superseded"
    assert r2[0] == "current"
    pointer = await db.fetchone("SELECT current_checkpoint_id FROM tasks WHERE id = %s", (tid,))
    assert pointer[0] == c2


async def test_brief_must_have_goal_and_state(db) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Brief(current_state="x")


# ---------- subtasks ----------


async def test_complete_subtask_is_five_in_one(db) -> None:
    uid, tid = await started_task(db, "s1")
    await service.plan_task(
        db.conn, tid, [service.PlanItem(op="add", title="step")],
        make_brief(), ctx(uid, "s1"),
    )
    sid = (await db.fetchone("SELECT id FROM subtasks WHERE task_id = %s", (tid,)))[0]

    await service.complete_subtask(db.conn, tid, sid, make_brief(), ctx(uid, "s1"))

    row = await db.fetchone(
        "SELECT status, completed_at FROM subtasks WHERE id = %s", (sid,)
    )
    assert row[0] == "done" and row[1] is not None
    cp = await db.fetchone(
        "SELECT id, kind, status FROM checkpoints "
        "WHERE task_id = %s ORDER BY created_at DESC LIMIT 1",
        (tid,),
    )
    assert cp[1] == "milestone" and cp[2] == "current"
    pointer = await db.fetchone("SELECT current_checkpoint_id FROM tasks WHERE id = %s", (tid,))
    assert pointer[0] == cp[0]
    types = {
        r[0]
        for r in await db.fetchall("SELECT event_type FROM events WHERE task_id = %s", (tid,))
    }
    assert "subtask_status_changed" in types and "checkpoint_written" in types


async def test_plan_remove_cancels_not_deletes(db) -> None:
    uid, tid = await started_task(db, "s1")
    await service.plan_task(
        db.conn, tid,
        [service.PlanItem(op="add", title="a"), service.PlanItem(op="add", title="b")],
        make_brief(), ctx(uid, "s1"),
    )
    sid = (await db.fetchone("SELECT id FROM subtasks WHERE title = %s", ("a",)))[0]
    await service.plan_task(
        db.conn, tid, [service.PlanItem(op="remove", subtask_id=sid)],
        make_brief(), ctx(uid, "s1"),
    )
    assert await db.count("subtasks", "id = %s", (sid,)) == 1  # 保留,置灰
    row = await db.fetchone("SELECT status FROM subtasks WHERE id = %s", (sid,))
    assert row[0] == "cancelled"


async def test_update_subtask_blocked_requires_note(db) -> None:
    uid, tid = await started_task(db, "s1")
    await service.plan_task(
        db.conn, tid, [service.PlanItem(op="add", title="x")],
        make_brief(), ctx(uid, "s1"),
    )
    sid = (await db.fetchone("SELECT id FROM subtasks WHERE task_id = %s", (tid,)))[0]
    with pytest.raises(DomainError) as exc:
        await service.update_subtask_status(db.conn, tid, sid, "blocked", "", ctx(uid, "s1"))
    assert exc.value.code == "note_required"


# ---------- task lifecycle ----------


async def test_block_unblock_flow(db) -> None:
    uid, tid = await started_task(db, "s1")
    await service.block_task(db.conn, tid, "waiting for review", ctx(uid, "s1"))
    blocked = await db.fetchone("SELECT status FROM tasks WHERE id = %s", (tid,))
    assert blocked[0] == "blocked"
    await service.unblock_task(db.conn, tid, "review done", ctx(uid, "s1"))
    unblocked = await db.fetchone("SELECT status FROM tasks WHERE id = %s", (tid,))
    assert unblocked[0] == "in_progress"


async def test_complete_task_rejects_open_subtasks(db) -> None:
    uid, tid = await started_task(db, "s1")
    await service.plan_task(
        db.conn, tid, [service.PlanItem(op="add", title="x")],
        make_brief(), ctx(uid, "s1"),
    )
    with pytest.raises(DomainError) as exc:
        await service.complete_task(db.conn, tid, "done", ctx(uid, "s1"))
    assert exc.value.code == "subtasks_pending"


async def test_complete_task_happy(db) -> None:
    uid, tid = await started_task(db, "s1")
    await service.complete_task(db.conn, tid, "race fixed and tested", ctx(uid, "s1"))
    row = await db.fetchone("SELECT status, completed_at FROM tasks WHERE id = %s", (tid,))
    assert row[0] == "done" and row[1] is not None


async def test_cancel_task_agent_rejected_human_ok(db) -> None:
    uid, tid = await started_task(db, "s1")
    with pytest.raises(DomainError) as exc:
        await service.cancel_task(db.conn, tid, "bored", ctx(uid, "s1", kind=Actor.AGENT))
    assert exc.value.code == "actor_not_allowed"
    await service.cancel_task(db.conn, tid, "pivoting", ctx(uid, kind=Actor.HUMAN))
    row = await db.fetchone("SELECT status FROM tasks WHERE id = %s", (tid,))
    assert row[0] == "cancelled"


# ---------- checkpoint reference / faulty (R-08, human ops) ----------


async def test_mark_faulty_clears_pointer(db) -> None:
    uid, tid = await started_task(db, "s1")
    cid = await service.checkpoint_task(
        db.conn, tid, make_brief(), "milestone", ctx(uid, "s1")
    )
    await service.mark_checkpoint_faulty(db.conn, tid, cid, uid)
    faulty = await db.fetchone("SELECT status FROM checkpoints WHERE id = %s", (cid,))
    assert faulty[0] == "faulty"
    pointer = await db.fetchone(
        "SELECT current_checkpoint_id FROM tasks WHERE id = %s", (tid,)
    )
    assert pointer == (None,)


async def test_set_reference_rejects_faulty(db) -> None:
    uid, tid = await started_task(db, "s1")
    c1 = await service.checkpoint_task(
        db.conn, tid, make_brief(), "milestone", ctx(uid, "s1")
    )
    c2 = await service.checkpoint_task(
        db.conn, tid, make_brief(), "milestone", ctx(uid, "s1")
    )
    await service.mark_checkpoint_faulty(db.conn, tid, c2, uid)
    with pytest.raises(DomainError) as exc:
        await service.set_reference_checkpoint(db.conn, tid, c2, uid)
    assert exc.value.code == "checkpoint_faulty"
    await service.set_reference_checkpoint(db.conn, tid, c1, uid)
    row = await db.fetchone("SELECT current_checkpoint_id FROM tasks WHERE id = %s", (tid,))
    assert row[0] == c1
    cur = await db.fetchone("SELECT status FROM checkpoints WHERE id = %s", (c1,))
    assert cur[0] == "current"
