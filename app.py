from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from parser import (
    SessionMeta,
    discover_sessions,
    format_duration,
    load_session,
    meta_from_dict,
)
from rendering import render_timeline

st.set_page_config(page_title="Claude Code Sessions", layout="wide")


def _local(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.astimezone() if dt.tzinfo else dt


def _fmt_dt(dt: datetime | None) -> str:
    dt = _local(dt)
    return dt.strftime("%Y-%m-%d %H:%M") if dt else "—"


def _list_page(sessions: list[dict[str, Any]]) -> None:
    header_l, header_r = st.columns([6, 1])
    with header_l:
        st.title("Claude Code Sessions")
        st.caption(f"Reading from `~/.claude/projects/` — {len(sessions)} session(s)")
    with header_r:
        st.write("")
        if st.button("🔄 Refresh", width="stretch"):
            st.cache_data.clear()
            st.rerun()

    if not sessions:
        st.info("No sessions found at `~/.claude/projects/`.")
        return

    total_messages = sum(s["message_count"] for s in sessions)
    total_in = sum(s["input_tokens"] for s in sessions)
    total_out = sum(s["output_tokens"] for s in sessions)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Sessions", f"{len(sessions):,}")
    c2.metric("Messages", f"{total_messages:,}")
    c3.metric("Input tokens", f"{total_in:,}")
    c4.metric("Output tokens", f"{total_out:,}")

    _render_daily_chart(sessions)

    df = _build_table(sessions)
    st.markdown("### Sessions")
    selection = st.dataframe(
        df.drop(columns=["session_id"]),
        hide_index=True,
        width="stretch",
        on_select="rerun",
        selection_mode="single-row",
    )
    selected_rows = selection.selection.rows if selection else []
    if selected_rows:
        sid = df.iloc[selected_rows[0]]["session_id"]
        st.query_params["session"] = sid
        st.rerun()


def _render_daily_chart(sessions: list[dict[str, Any]]) -> None:
    today = datetime.now().date()
    start_day = today - timedelta(days=29)
    counts: dict[Any, int] = {start_day + timedelta(days=i): 0 for i in range(30)}
    for s in sessions:
        ts = s.get("start_time")
        if not ts:
            continue
        try:
            dt = datetime.fromisoformat(ts)
        except ValueError:
            continue
        d = _local(dt).date() if dt.tzinfo else dt.date()
        if start_day <= d <= today:
            counts[d] = counts.get(d, 0) + 1
    series = pd.Series(counts, name="sessions")
    series.index = pd.to_datetime(series.index)
    st.markdown("### Sessions per day (last 30 days)")
    st.bar_chart(series, height=180)


def _build_table(sessions: list[dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for s in sessions:
        start = datetime.fromisoformat(s["start_time"]) if s.get("start_time") else None
        rows.append(
            {
                "session_id": s["session_id"],
                "Project": Path(s["project_path"]).name or s["project_path"],
                "Started": _fmt_dt(start),
                "Duration": format_duration(s["duration_seconds"]),
                "Messages": s["message_count"],
                "Tools": s["tool_call_count"],
                "Model": s["latest_model"] or "—",
                "Input tokens": s["input_tokens"],
                "Output tokens": s["output_tokens"],
            }
        )
    return pd.DataFrame(rows)


def _detail_page(sessions: list[dict[str, Any]], session_id: str) -> None:
    match = next((s for s in sessions if s["session_id"] == session_id), None)
    if not match:
        st.warning(f"Session `{session_id}` not found.")
        if st.button("← Back to list"):
            st.query_params.clear()
            st.rerun()
        return

    if st.button("← Back"):
        st.query_params.clear()
        st.rerun()

    meta = meta_from_dict(match)
    _render_detail_header(meta)
    st.divider()

    try:
        events = load_session(meta.file_path)
    except Exception as exc:
        st.error(f"Failed to load session: {exc}")
        return
    if not events:
        st.info("This session file is empty.")
        return
    render_timeline(events)


def _render_detail_header(meta: SessionMeta) -> None:
    st.title(Path(meta.project_path).name or meta.project_path)
    st.caption(meta.project_path)
    st.code(meta.session_id, language="text")
    cols = st.columns(4)
    cols[0].metric("Started", _fmt_dt(meta.start_time))
    cols[1].metric("Ended", _fmt_dt(meta.end_time))
    cols[2].metric("Duration", format_duration(meta.duration_seconds))
    cols[3].metric("Model", meta.latest_model or "—")
    cols2 = st.columns(4)
    cols2[0].metric("Messages", f"{meta.message_count:,}")
    cols2[1].metric("Tool calls", f"{meta.tool_call_count:,}")
    cols2[2].metric("Input tokens", f"{meta.input_tokens:,}")
    cols2[3].metric("Output tokens", f"{meta.output_tokens:,}")
    if meta.cache_creation_tokens or meta.cache_read_tokens:
        st.caption(
            f"Cache: created {meta.cache_creation_tokens:,} · read {meta.cache_read_tokens:,}"
        )
    if meta.parse_errors:
        st.warning(f"{meta.parse_errors} malformed line(s) skipped while reading this file.")


def main() -> None:
    sessions = discover_sessions()
    session_id = st.query_params.get("session")
    if session_id:
        _detail_page(sessions, session_id)
    else:
        _list_page(sessions)


if __name__ == "__main__":
    main()
