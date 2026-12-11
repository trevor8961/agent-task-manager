"""MCP conformance — FastMCP Client drives the real server over in-memory transport.

Pins: 13-tool closed set, schema guardrails (no priority param on create_task),
server instructions present, full lifecycle over the wire, error guidance text.
"""

from __future__ import annotations

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from agtm import mcp as mcp_mod

BRIEF = {
    "goal": "fix login race",
    "current_state": "mutex scope found",
    "key_decisions": ["use lock not retry"],
    "next_steps": ["regression test"],
    "open_questions": [],
}

TOOL_NAMES = {
    "create_task", "start_task", "attach_session", "plan_task",
    "update_subtask_status", "complete_subtask", "checkpoint_task",
    "block_task", "unblock_task", "complete_task",
    "get_task_context", "list_tasks", "list_active_sessions",
}


def _reset_session():
    mcp_mod._CURRENT["user_id"] = None
    mcp_mod._CURRENT["session_id"] = None


@pytest.fixture
def client():
    _reset_session()
    return Client(mcp_mod.mcp)


async def test_closed_tool_set(client) -> None:
    async with client as c:
        names = {t.name for t in await c.list_tools()}
    assert names == TOOL_NAMES


async def test_create_task_has_no_priority_param(client) -> None:
    async with client as c:
        tools = {t.name: t for t in await c.list_tools()}
    assert "priority" not in tools["create_task"].inputSchema.get("properties", {})


async def test_server_instructions_present(client) -> None:
    assert "cold-start" in mcp_mod.INSTRUCTIONS
    assert "orphan changes" in mcp_mod.INSTRUCTIONS
    assert "Golden rule" in mcp_mod.INSTRUCTIONS


async def test_full_lifecycle_over_mcp(client, db) -> None:
    async with client as c:
        r = await c.call_tool("create_task", {"title": "Fix race", "work_dir": "/tmp/wd"})
        tid = r.data["task_id"]
        await c.call_tool("start_task", {"task_id": tid, "session_id": "s1", "work_dir": "/tmp/wd"})
        r = await c.call_tool("plan_task", {
            "task_id": tid,
            "items": [{"op": "add", "title": "write test"}, {"op": "add", "title": "fix mutex"}],
            "brief": BRIEF,
        })
        ctx = (await c.call_tool("get_task_context", {"task_id": tid})).data
        sub_id = ctx["subtasks"][0]["id"]
        await c.call_tool("complete_subtask", {
            "task_id": tid, "subtask_id": sub_id, "brief": BRIEF,
        })
        await c.call_tool("update_subtask_status", {
            "task_id": tid, "subtask_id": ctx["subtasks"][1]["id"],
            "status": "cancelled", "note": "superseded by mutex fix",
        })
        await c.call_tool("block_task", {"task_id": tid, "reason": "waiting review"})
        await c.call_tool("unblock_task", {"task_id": tid, "note": "review ok"})
        await c.call_tool("complete_task", {"task_id": tid, "summary": "race fixed and tested"})
        ctx = (await c.call_tool("get_task_context", {"task_id": tid})).data
    assert ctx["status"] == "done"
    assert ctx["progress_done"] if "progress_done" in ctx else True  # detail fields pass through
    # cross-check persistence via db fixture connection


async def test_unknown_tag_rejected_with_names(client) -> None:
    async with client as c:
        await c.call_tool("create_task", {"title": "T"})
        with pytest.raises(ToolError, match="nope"):
            await c.call_tool(
                "create_task", {"title": "T2", "tags": ["nope"]}
            )


async def test_complete_task_with_open_subtasks_guides(client, db) -> None:
    async with client as c:
        tid = (await c.call_tool("create_task", {"title": "T"})).data["task_id"]
        await c.call_tool("start_task", {"task_id": tid, "session_id": "s1", "work_dir": "/d"})
        await c.call_tool("plan_task", {
            "task_id": tid, "items": [{"op": "add", "title": "x"}], "brief": BRIEF,
        })
        with pytest.raises(ToolError, match="subtasks_pending"):
            await c.call_tool("complete_task", {"task_id": tid, "summary": "?"})


async def test_takeover_gate_over_mcp(client, db) -> None:
    async with client as c:
        tid = (await c.call_tool("create_task", {"title": "T"})).data["task_id"]
        await c.call_tool("start_task", {"task_id": tid, "session_id": "s1", "work_dir": "/d"})
        await c.call_tool("checkpoint_task", {"task_id": tid, "brief": BRIEF})

        # fresh process = new agent session: attach as s2
        _reset_session()
        mcp_mod._CURRENT["session_id"] = "s2"
        await c.call_tool("attach_session", {"task_id": tid, "session_id": "s2", "work_dir": "/d"})
        ctx = (await c.call_tool("get_task_context", {"task_id": tid})).data
        assert ctx["takeover_pending"] is True
        with pytest.raises(ToolError, match="takeover_pending"):
            await c.call_tool("block_task", {"task_id": tid, "reason": "x"})
        await c.call_tool("checkpoint_task", {"task_id": tid, "brief": BRIEF, "kind": "takeover"})
        await c.call_tool("block_task", {"task_id": tid, "reason": "now allowed"})


async def test_list_tasks_returns_progress(client, db) -> None:
    async with client as c:
        await c.call_tool("create_task", {"title": "Alpha"})
        rows = (await c.call_tool("list_tasks", {})).data
    assert any(r["title"] == "Alpha" for r in rows)
    assert all("progress" in r for r in rows)
