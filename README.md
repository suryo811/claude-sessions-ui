# Claude Sessions UI

Local Streamlit dashboard for browsing your Claude Code sessions stored under `~/.claude/projects/`.

## Features

- List page with metric tiles (sessions, messages, input/output tokens), a 30-day sessions-per-day bar chart, and a clickable table of every session (newest first).
- Detail page with full conversation timeline: user/assistant text, collapsed thinking blocks, formatted tool calls (Bash, Edit, Read, Grep, Glob, Write, Task, generic JSON fallback), and tool results.
- Rejected tool calls render as `🚫 Rejected by user`.
- Sub-agent (`Task` tool) conversations collapse into a single expander at the parent tool call.
- Refresh button clears the in-memory cache and reloads from disk.

## Install & run

```bash
cd ~/Desktop/claude-sessions-ui
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/streamlit run app.py
```

Then open the URL Streamlit prints (default `http://localhost:8501`).

## Notes

- The app only reads files; it does not modify anything under `~/.claude/`.
- Session counts and tokens are computed from the assistant `usage` field in each event.
- Project paths are taken from the `cwd` field on the first event when available, with a heuristic fallback that decodes the folder name (`-` → `/`, `--` → `/.`).
- Non-conversational event types (`file-history-snapshot`, `attachment`, `permission-mode`, `system`, etc.) are skipped in the timeline.
