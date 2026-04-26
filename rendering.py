from __future__ import annotations

import difflib
import json
from typing import Any

import streamlit as st

from parser import _content_blocks, group_sidechains

MAX_RESULT_CHARS = 4000
REJECTION_MARKER = "The user doesn't want to proceed with this tool use"


def render_timeline(events: list[dict[str, Any]]) -> None:
    """Render the conversation top-to-bottom. Tool results are rendered against their
    parent tool_use, so user events that contain only tool_results are skipped here.
    """
    main, sidechains = group_sidechains(events)

    # Build a map: tool_use_id -> tool_result block, scanning all user events.
    tool_results: dict[str, dict[str, Any]] = {}
    for ev in main:
        if ev.get("type") != "user":
            continue
        for b in _content_blocks(ev):
            if b.get("type") == "tool_result":
                tu_id = b.get("tool_use_id")
                if isinstance(tu_id, str):
                    tool_results[tu_id] = b

    for ev in main:
        etype = ev.get("type")
        if etype == "user":
            _render_user(ev)
        elif etype == "assistant":
            _render_assistant(ev, tool_results, sidechains)


def _render_user(event: dict[str, Any]) -> None:
    if event.get("isMeta"):
        return
    msg = event.get("message", {}) or {}
    content = msg.get("content")
    text_parts: list[str] = []
    if isinstance(content, str):
        text_parts.append(content)
    elif isinstance(content, list):
        for b in content:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text":
                t = b.get("text")
                if isinstance(t, str):
                    text_parts.append(t)
            # tool_result blocks are rendered against their parent tool_use elsewhere
    if not text_parts:
        return
    text = "\n\n".join(text_parts).strip()
    if not text:
        return
    with st.chat_message("user"):
        st.markdown(text)


def _render_assistant(
    event: dict[str, Any],
    tool_results: dict[str, dict[str, Any]],
    sidechains: dict[str, list[dict[str, Any]]],
) -> None:
    blocks = _content_blocks(event)
    if not blocks:
        return
    with st.chat_message("assistant"):
        for b in blocks:
            btype = b.get("type")
            if btype == "text":
                t = b.get("text")
                if isinstance(t, str) and t.strip():
                    st.markdown(t)
            elif btype == "thinking":
                t = b.get("thinking")
                if isinstance(t, str) and t.strip():
                    with st.expander("💭 Thinking", expanded=False):
                        st.markdown(t)
            elif btype == "tool_use":
                _render_tool_use(b, tool_results.get(b.get("id", "")), sidechains.get(b.get("id", "")))


def _render_tool_use(
    block: dict[str, Any],
    result: dict[str, Any] | None,
    sidechain_events: list[dict[str, Any]] | None,
) -> None:
    name = block.get("name", "Tool")
    inp = block.get("input") or {}
    if not isinstance(inp, dict):
        inp = {"value": inp}
    renderer = _TOOL_RENDERERS.get(name, _render_generic)
    st.markdown(f"**🔧 {name}**")
    renderer(inp, sidechain_events)
    _render_tool_result(result)


def _render_bash(inp: dict[str, Any], _sc: list[dict[str, Any]] | None) -> None:
    cmd = inp.get("command", "")
    desc = inp.get("description")
    if isinstance(desc, str) and desc.strip():
        st.caption(desc)
    if cmd:
        st.code(cmd, language="bash")


def _render_edit(inp: dict[str, Any], _sc: list[dict[str, Any]] | None) -> None:
    fp = inp.get("file_path", "")
    old = inp.get("old_string", "")
    new = inp.get("new_string", "")
    if fp:
        st.caption(f"`{fp}`")
    if isinstance(old, str) and isinstance(new, str):
        diff = difflib.unified_diff(
            old.splitlines(), new.splitlines(), fromfile="before", tofile="after", lineterm=""
        )
        diff_text = "\n".join(list(diff)[:200])
        if diff_text:
            st.code(diff_text, language="diff")


def _render_write(inp: dict[str, Any], _sc: list[dict[str, Any]] | None) -> None:
    fp = inp.get("file_path", "")
    content = inp.get("content", "")
    if fp:
        st.caption(f"`{fp}`")
    if isinstance(content, str):
        st.caption(f"_{len(content)} chars / {content.count(chr(10)) + 1} lines_")


def _render_read(inp: dict[str, Any], _sc: list[dict[str, Any]] | None) -> None:
    fp = inp.get("file_path", "")
    offset = inp.get("offset")
    limit = inp.get("limit")
    if fp:
        st.caption(f"`{fp}`")
    if offset is not None or limit is not None:
        st.caption(f"offset={offset} limit={limit}")


def _render_grep(inp: dict[str, Any], _sc: list[dict[str, Any]] | None) -> None:
    pattern = inp.get("pattern", "")
    path = inp.get("path") or inp.get("file_path") or ""
    if pattern:
        st.code(pattern, language="text")
    if path:
        st.caption(f"in `{path}`")


def _render_glob(inp: dict[str, Any], _sc: list[dict[str, Any]] | None) -> None:
    pattern = inp.get("pattern", "")
    path = inp.get("path", "")
    if pattern:
        st.code(pattern, language="text")
    if path:
        st.caption(f"in `{path}`")


def _render_task(inp: dict[str, Any], sidechain_events: list[dict[str, Any]] | None) -> None:
    desc = inp.get("description", "")
    prompt = inp.get("prompt", "")
    subtype = inp.get("subagent_type")
    if subtype:
        st.caption(f"sub-agent: `{subtype}`")
    if desc:
        st.markdown(f"**{desc}**")
    if prompt:
        with st.expander("Task prompt", expanded=False):
            st.markdown(prompt)
    if sidechain_events:
        with st.expander(f"Sub-agent conversation ({len(sidechain_events)} events)", expanded=False):
            render_timeline(sidechain_events)


def _render_generic(inp: dict[str, Any], _sc: list[dict[str, Any]] | None) -> None:
    st.json(inp, expanded=False)


_TOOL_RENDERERS = {
    "Bash": _render_bash,
    "Edit": _render_edit,
    "Write": _render_write,
    "Read": _render_read,
    "Grep": _render_grep,
    "Glob": _render_glob,
    "Task": _render_task,
}


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for b in content:
            if isinstance(b, dict):
                if b.get("type") == "text" and isinstance(b.get("text"), str):
                    out.append(b["text"])
                else:
                    out.append(json.dumps(b, ensure_ascii=False))
            else:
                out.append(str(b))
        return "\n".join(out)
    if content is None:
        return ""
    return json.dumps(content, ensure_ascii=False)


def _render_tool_result(result: dict[str, Any] | None) -> None:
    if not result:
        return
    text = _result_text(result.get("content"))
    is_error = bool(result.get("is_error"))
    if is_error and REJECTION_MARKER in text:
        st.error("🚫 Rejected by user")
        return
    if not text.strip():
        return
    label = "Result (error)" if is_error else "Result"
    truncated = False
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + "\n…(truncated)"
        truncated = True
    with st.expander(label + (" — truncated" if truncated else ""), expanded=False):
        st.code(text, language="text")
