from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import streamlit as st

PROJECTS_DIR = Path("~/.claude/projects").expanduser()

# Event types we count or render. Everything else is metadata that we ignore for
# both the timeline and the aggregate counts.
CONVERSATIONAL_TYPES = {"user", "assistant"}


@dataclass
class SessionMeta:
    session_id: str
    file_path: str
    project_path: str
    start_time: datetime | None
    end_time: datetime | None
    duration_seconds: float
    message_count: int
    tool_call_count: int
    latest_model: str
    input_tokens: int
    output_tokens: int
    cache_creation_tokens: int
    cache_read_tokens: int
    parse_errors: int

    @property
    def project_name(self) -> str:
        return Path(self.project_path).name or self.project_path


def decode_project_folder(name: str) -> str:
    """Folder name -> absolute path. Best-effort fallback only.

    Claude Code's encoding is lossy: both '/' and '.' map to '-', so e.g.
    '/Users/me/.claude' becomes '-Users-me--claude'. We invert with the heuristic
    '--' -> '/.', single '-' -> '/'. Good enough for display when cwd is missing.
    """
    segments = name.split("--")
    return "/.".join(s.replace("-", "/") for s in segments)


def _parse_ts(s: Any) -> datetime | None:
    if not isinstance(s, str):
        return None
    try:
        # Python 3.9 fromisoformat does not accept 'Z'.
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def _iter_lines(path: Path) -> Iterable[tuple[dict[str, Any] | None, bool]]:
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line), True
            except json.JSONDecodeError:
                yield None, False


def _content_blocks(event: dict[str, Any]) -> list[dict[str, Any]]:
    msg = event.get("message")
    if not isinstance(msg, dict):
        return []
    content = msg.get("content")
    if isinstance(content, list):
        return [b for b in content if isinstance(b, dict)]
    return []


def load_session(file_path: str | Path) -> list[dict[str, Any]]:
    """Read all events, dedupe by uuid, return in timestamp order."""
    seen: set[str] = set()
    events: list[dict[str, Any]] = []
    for ev, ok in _iter_lines(Path(file_path)):
        if not ok or ev is None:
            continue
        uid = ev.get("uuid")
        if uid:
            if uid in seen:
                continue
            seen.add(uid)
        events.append(ev)
    events.sort(key=lambda e: _parse_ts(e.get("timestamp")) or datetime.min.replace(tzinfo=timezone.utc))
    return events


def _summarize(file_path: Path) -> SessionMeta:
    session_id = file_path.stem
    project_path = decode_project_folder(file_path.parent.name)
    start_time: datetime | None = None
    end_time: datetime | None = None
    message_count = 0
    tool_call_count = 0
    latest_model = ""
    latest_model_ts: datetime | None = None
    input_tokens = output_tokens = cache_creation = cache_read = 0
    parse_errors = 0
    cwd_seen = ""

    for ev, ok in _iter_lines(file_path):
        if not ok or ev is None:
            parse_errors += 1
            continue
        ts = _parse_ts(ev.get("timestamp"))
        if ts:
            if start_time is None or ts < start_time:
                start_time = ts
            if end_time is None or ts > end_time:
                end_time = ts
        if not cwd_seen and isinstance(ev.get("cwd"), str):
            cwd_seen = ev["cwd"]
        etype = ev.get("type")
        if etype not in CONVERSATIONAL_TYPES:
            continue
        if ev.get("isSidechain"):
            continue
        if ev.get("isMeta"):
            continue
        # Skip user events that are purely tool_result deliveries (no text from user).
        if etype == "user":
            blocks = _content_blocks(ev)
            user_text_only = isinstance(ev.get("message", {}).get("content"), str)
            has_text_block = any(b.get("type") == "text" for b in blocks)
            only_tool_results = blocks and all(b.get("type") == "tool_result" for b in blocks)
            if only_tool_results and not user_text_only and not has_text_block:
                continue
        message_count += 1
        if etype == "assistant":
            for b in _content_blocks(ev):
                if b.get("type") == "tool_use":
                    tool_call_count += 1
            usage = ev.get("message", {}).get("usage") or {}
            input_tokens += int(usage.get("input_tokens") or 0)
            output_tokens += int(usage.get("output_tokens") or 0)
            cache_creation += int(usage.get("cache_creation_input_tokens") or 0)
            cache_read += int(usage.get("cache_read_input_tokens") or 0)
            model = ev.get("message", {}).get("model")
            if isinstance(model, str) and ts and (latest_model_ts is None or ts >= latest_model_ts):
                latest_model = model
                latest_model_ts = ts

    if cwd_seen:
        project_path = cwd_seen
    duration = (end_time - start_time).total_seconds() if start_time and end_time else 0.0
    return SessionMeta(
        session_id=session_id,
        file_path=str(file_path),
        project_path=project_path,
        start_time=start_time,
        end_time=end_time,
        duration_seconds=duration,
        message_count=message_count,
        tool_call_count=tool_call_count,
        latest_model=latest_model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_creation_tokens=cache_creation,
        cache_read_tokens=cache_read,
        parse_errors=parse_errors,
    )


@st.cache_data(show_spinner="Scanning sessions...")
def discover_sessions(projects_dir: str = str(PROJECTS_DIR)) -> list[dict[str, Any]]:
    """Cacheable wrapper. Returns dicts (Streamlit hashes them more reliably than dataclasses)."""
    root = Path(projects_dir)
    if not root.exists():
        return []
    out: list[SessionMeta] = []
    for f in root.glob("*/*.jsonl"):
        try:
            out.append(_summarize(f))
        except Exception:
            # Last-resort: skip files we cannot summarize at all.
            continue
    out.sort(key=lambda m: m.start_time or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return [_meta_to_dict(m) for m in out]


def _meta_to_dict(m: SessionMeta) -> dict[str, Any]:
    d = asdict(m)
    d["start_time"] = m.start_time.isoformat() if m.start_time else None
    d["end_time"] = m.end_time.isoformat() if m.end_time else None
    return d


def meta_from_dict(d: dict[str, Any]) -> SessionMeta:
    return SessionMeta(
        session_id=d["session_id"],
        file_path=d["file_path"],
        project_path=d["project_path"],
        start_time=_parse_ts(d.get("start_time")),
        end_time=_parse_ts(d.get("end_time")),
        duration_seconds=d.get("duration_seconds", 0.0),
        message_count=d.get("message_count", 0),
        tool_call_count=d.get("tool_call_count", 0),
        latest_model=d.get("latest_model", ""),
        input_tokens=d.get("input_tokens", 0),
        output_tokens=d.get("output_tokens", 0),
        cache_creation_tokens=d.get("cache_creation_tokens", 0),
        cache_read_tokens=d.get("cache_read_tokens", 0),
        parse_errors=d.get("parse_errors", 0),
    )


def group_sidechains(events: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """Split events into (main, {task_tool_use_id: [sidechain_events_in_order]}).

    Each Task tool use spawns a sidechain whose events have isSidechain=True. We attach
    each sidechain event to the closest ancestor Task tool_use_id by walking parentUuid.
    """
    main: list[dict[str, Any]] = []
    side: list[dict[str, Any]] = []
    for ev in events:
        (side if ev.get("isSidechain") else main).append(ev)

    # Build uuid -> event map (main + side) so we can walk parents.
    by_uuid: dict[str, dict[str, Any]] = {e["uuid"]: e for e in events if e.get("uuid")}
    # Map task tool_use ids to lists, keyed by the assistant event uuid that produced them.
    task_by_assistant_uuid: dict[str, str] = {}
    for ev in main:
        if ev.get("type") != "assistant":
            continue
        for b in _content_blocks(ev):
            if b.get("type") == "tool_use" and b.get("name") == "Task":
                tu_id = b.get("id")
                if isinstance(tu_id, str):
                    task_by_assistant_uuid[ev["uuid"]] = tu_id

    grouped: dict[str, list[dict[str, Any]]] = {tu_id: [] for tu_id in task_by_assistant_uuid.values()}
    for ev in side:
        # Walk up parent chain to find the assistant event whose Task spawned this sidechain.
        cur = ev
        depth = 0
        owner_tool_id: str | None = None
        while cur and depth < 1000:
            parent_uuid = cur.get("parentUuid")
            if not parent_uuid:
                break
            if parent_uuid in task_by_assistant_uuid:
                owner_tool_id = task_by_assistant_uuid[parent_uuid]
                break
            cur = by_uuid.get(parent_uuid)
            depth += 1
        if owner_tool_id is not None:
            grouped[owner_tool_id].append(ev)
    return main, grouped


def format_duration(seconds: float) -> str:
    if seconds <= 0:
        return "—"
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m}m {s}s"
    if m:
        return f"{m}m {s}s"
    return f"{s}s"
