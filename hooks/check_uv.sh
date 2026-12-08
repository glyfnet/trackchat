#!/bin/sh
# SessionStart hook: warn when uv, the plugin's one prerequisite, is missing
# (NFR-09). It runs without uv or Python, so it is plain POSIX sh. Prints
# nothing when uv is found. On Windows it needs Git Bash, which Claude Code
# uses for hooks when it is installed; without it the hook fails quietly and
# /rekordbox:setup still explains what is missing.
if command -v uv >/dev/null 2>&1; then
    exit 0
fi
msg='The rekordbox plugin needs uv, which is not installed or not on PATH. Install it (macOS: brew install uv, or curl -LsSf https://astral.sh/uv/install.sh | sh; Windows: winget install --id=astral-sh.uv -e), then restart Claude Code and run /rekordbox:setup.'
printf '{"systemMessage": "%s", "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "%s"}}\n' "$msg" "$msg"
