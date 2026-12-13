#!/usr/bin/env python3
"""Minimal zero-dependency MCP stdio server exposing OpenCode as a subagent.

Imports the sibling ``oc_exec`` module from this file's directory, so the whole
skill is relocatable: no absolute paths and no third-party dependencies.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import oc_exec  # noqa: E402

SERVER_INFO = {
    "name": "opencode-subagent-runner",
    "version": "1.0.0",
}

TOOLS = [
    {
        "name": "opencode_execute",
        "description": (
            "Delegate an implementation, editing, refactoring, or shell execution task "
            "to OpenCode running on free models (cost: $0). Provide clear architectural "
            "directions, exact file paths, constraints, and verification commands."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {
                    "type": "string",
                    "description": "Self-contained directions, specs, file paths, and acceptance criteria.",
                },
                "workdir": {
                    "type": "string",
                    "description": "Absolute path to the workspace or project directory.",
                },
                "model": {
                    "type": "string",
                    "description": "Optional free model override (defaults to automatic free-model fallback chain).",
                },
                "agent": {
                    "type": "string",
                    "description": "Optional OpenCode agent name (e.g. build, plan).",
                },
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional file paths to attach to the OpenCode prompt.",
                },
            },
            "required": ["task", "workdir"],
        },
    },
    {
        "name": "opencode_continue",
        "description": (
            "Continue an existing OpenCode subagent session with follow-up directions or fixes "
            "using its session_id."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "Session ID returned by a previous opencode_execute call.",
                },
                "task": {
                    "type": "string",
                    "description": "Follow-up instructions, review feedback, or fixes to apply.",
                },
                "workdir": {
                    "type": "string",
                    "description": "Absolute path to the workspace or project directory.",
                },
                "model": {
                    "type": "string",
                    "description": "Optional free model override.",
                },
            },
            "required": ["session_id", "task", "workdir"],
        },
    },
    {
        "name": "opencode_models",
        "description": "List available free models configured in OpenCode and the default fallback chain.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "provider_filter": {
                    "type": "string",
                    "description": "Optional provider prefix filter (e.g. opencode, kilo, openrouter).",
                },
            },
        },
    },
]


def send_message(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload) + "\n")
    sys.stdout.flush()


def send_result(req_id: Any, result: Any) -> None:
    send_message({"jsonrpc": "2.0", "id": req_id, "result": result})


def send_error(req_id: Any, code: int, message: str) -> None:
    send_message({"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}})


def format_execution_report(res: dict[str, Any]) -> str:
    """Format an OpenCode execution result cleanly for the parent reasoning agent."""
    if res.get("status") != "ok":
        return json.dumps(res, indent=2)

    cost = res.get("cost") or 0.0
    try:
        cost_line = f"${float(cost):.4f}"
    except (TypeError, ValueError):
        cost_line = str(cost)

    lines = [
        "Status: ok",
        f"Model: {res.get('model_used')}",
        f"Session ID: {res.get('session_id')}",
        f"Workdir: {res.get('workdir')}",
        f"Cost: {cost_line}",
    ]
    tools = res.get("tools_used") or []
    if tools:
        lines.append("Tools Used:")
        for t in tools:
            detail = t.get("path") or t.get("command") or ""
            lines.append(f"  - {t.get('tool')} [{t.get('status')}]: {detail}".rstrip())
    if res.get("attempts"):
        lines.append(f"Fallback Attempts: {json.dumps(res['attempts'])}")
    lines.append("\nResponse:\n" + (res.get("response") or "(no text response)"))
    return "\n".join(lines)


def handle_tool_call(name: str, args: dict[str, Any]) -> tuple[str, bool]:
    if name == "opencode_execute":
        res = oc_exec.run_opencode(
            task=args["task"],
            workdir=args["workdir"],
            model=args.get("model"),
            agent=args.get("agent"),
            files=args.get("files"),
        )
        return format_execution_report(res), res.get("status") != "ok"

    if name == "opencode_continue":
        res = oc_exec.run_opencode(
            task=args["task"],
            workdir=args["workdir"],
            model=args.get("model"),
            session_id=args["session_id"],
        )
        return format_execution_report(res), res.get("status") != "ok"

    if name == "opencode_models":
        res = oc_exec.list_free_models(provider_filter=args.get("provider_filter"))
        return json.dumps(res, indent=2), res.get("status") != "ok"

    raise ValueError(f"Unknown tool: {name}")


def main() -> int:
    while True:
        raw_line = sys.stdin.readline()
        if not raw_line:
            break
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            send_error(None, -32700, f"Parse error: {exc}")
            continue

        req_id = msg.get("id")
        method = msg.get("method")
        params = msg.get("params") or {}

        # Notifications have no id and expect no response.
        if req_id is None:
            continue

        try:
            if method == "initialize":
                proto = params.get("protocolVersion") or "2024-11-05"
                send_result(
                    req_id,
                    {
                        "protocolVersion": proto,
                        "capabilities": {"tools": {}},
                        "serverInfo": SERVER_INFO,
                    },
                )
            elif method == "ping":
                send_result(req_id, {})
            elif method == "tools/list":
                send_result(req_id, {"tools": TOOLS})
            elif method == "tools/call":
                tool_name = params.get("name", "")
                arguments = params.get("arguments") or {}
                text, is_error = handle_tool_call(tool_name, arguments)
                send_result(
                    req_id,
                    {
                        "content": [{"type": "text", "text": text}],
                        "isError": is_error,
                    },
                )
            else:
                send_error(req_id, -32601, f"Method not found: {method}")
        except Exception as exc:  # noqa: BLE001
            send_result(
                req_id,
                {
                    "content": [{"type": "text", "text": f"Internal error: {exc}"}],
                    "isError": True,
                },
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
