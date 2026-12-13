#!/usr/bin/env python3
"""Execute tasks in OpenCode using dynamically-discovered free models.

This module is intentionally portable: it never assumes a specific user, home
directory, operating system, or a fixed list of "known good" models. Free
models are discovered live from the current user's OpenCode installation, and
that live discovery is always preferred over any baked-in fallback.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

# Providers that run locally and therefore never bill per token. Any model from
# these providers is treated as free even when its metadata carries no cost.
LOCAL_FREE_PROVIDERS = {"ollama", "lmstudio", "llamacpp", "vllm", "local"}

# Last-resort chain used ONLY when live `opencode models` discovery fails or
# returns zero free models. It must never override live, per-machine results.
DEFAULT_FREE_MODELS = [
    "opencode/big-pickle",
    "opencode/deepseek-v4.1-flash-free",
    "opencode/mimo-v2.6-flash-free",
    "opencode/hy4-flash-free",
]

MAX_CHAIN_CANDIDATES = 8
RECOMMENDED_TOP_N = 5

# Free models that do not advertise "free" in their ID but are known to be $0.
FREE_MODEL_ALWAYS = {"opencode/big-pickle"}

# Model-ID fragments that mark a model as unfit for a tool-calling coding agent
# (content-safety guards, image generators, embeddings, speech, etc.).
EXCLUDED_MODEL_TOKENS = (
    "guard",
    "safety",
    "flux",
    "paligemma",
    "bge-",
    "allam",
    "pareto-code",
    "lyria",
    "whisper",
    "tts",
    "embed",
)

# Provider preference: native free models first, then strong coding gateways.
PROVIDER_BONUSES = {
    "opencode": 25.0,
    "kilo": 15.0,
    "openrouter": 15.0,
    "nvidia": 15.0,
}
OTHER_PROVIDER_BONUS = 4.0
OTHER_PROVIDERS = {"huggingface", "cerebras", "groq"}

# Slight priority for families that are known to handle agentic coding well.
CODING_FAMILY_BONUSES = {
    "big-pickle": 8.0,
    "deepseek": 8.0,
    "qwen": 8.0,
    "glm": 8.0,
    "kimi": 8.0,
    "nemotron": 6.0,
    "mimo": 6.0,
    "ling": 5.0,
    "hy4": 5.0,
}

TOOL_CALL_BONUS = 40.0
UNKNOWN_TOOL_CALL_BONUS = 10.0
REASONING_BONUS = 12.0
CONTEXT_SCORE_CAP = 20.0
RECENCY_SCORE_CAP = 10.0
RECENCY_EPOCH = date(2025, 1, 1)


def _home() -> Path:
    return Path.home()


def find_opencode_bin() -> str:
    """Resolve the opencode executable path across the common install layouts."""
    env_bin = os.environ.get("OPENCODE_BIN")
    if env_bin and Path(env_bin).expanduser().is_file():
        return str(Path(env_bin).expanduser())

    which_bin = shutil.which("opencode")
    if which_bin:
        return which_bin

    home = _home()
    candidates = [
        home / ".opencode" / "bin" / "opencode",
        home / ".opencode" / "bin" / "opencode.exe",
        home / ".local" / "bin" / "opencode",
        home / ".local" / "bin" / "opencode.exe",
        Path("/usr/local/bin/opencode"),
        Path("/opt/homebrew/bin/opencode"),
        Path("/usr/bin/opencode"),
    ]
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "opencode" / "bin" / "opencode.exe")
        candidates.append(Path(local_app_data) / "Programs" / "opencode" / "opencode.exe")

    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)

    raise FileNotFoundError(
        "Could not find the 'opencode' executable. Install OpenCode, add it to "
        "PATH, or set the OPENCODE_BIN environment variable to its full path."
    )


def find_model_cache_path() -> Path | None:
    """Locate OpenCode's models.json cache across OSes and XDG layouts."""
    env_path = os.environ.get("OPENCODE_MODELS_CACHE")
    if env_path:
        candidate = Path(env_path).expanduser()
        if candidate.is_file():
            return candidate

    candidates: list[Path] = []
    xdg_cache = os.environ.get("XDG_CACHE_HOME")
    if xdg_cache:
        candidates.append(Path(xdg_cache).expanduser() / "opencode" / "models.json")

    home = _home()
    candidates.append(home / ".cache" / "opencode" / "models.json")
    # macOS conventional cache location.
    candidates.append(home / "Library" / "Caches" / "opencode" / "models.json")

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "opencode" / "models.json")

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def load_model_metadata_cache() -> dict[str, dict[str, Any]]:
    """Load the OpenCode model cache into a flat ``provider/model`` metadata map.

    Returns an empty mapping when the cache is missing, unreadable, or corrupt.
    """
    cache_path = find_model_cache_path()
    if cache_path is None:
        return {}
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}

    cache: dict[str, dict[str, Any]] = {}
    for provider, entry in raw.items():
        if not isinstance(entry, dict):
            continue
        models = entry.get("models")
        if isinstance(models, dict):
            for model_id, meta in models.items():
                if isinstance(meta, dict):
                    cache[f"{provider}/{model_id}"] = meta
        elif "/" in provider and any(key in entry for key in ("cost", "tool_call", "id")):
            # Tolerate caches that already store flat "provider/model" keys.
            cache[provider] = entry
    return cache


def _provider_of(model_id: str) -> str:
    return model_id.split("/", 1)[0].lower()


def _metadata_context(meta: dict[str, Any]) -> int | None:
    """Extract ``limit.context`` from cached model metadata."""
    limit = meta.get("limit")
    if isinstance(limit, dict):
        context = limit.get("context")
        if isinstance(context, (int, float)) and context > 0:
            return int(context)
    return None


def _metadata_release_date(meta: dict[str, Any]) -> str | None:
    """Extract a usable ``release_date`` string from cached model metadata."""
    value = meta.get("release_date")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _parse_release_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _extra_free_models() -> set[str]:
    raw = os.environ.get("OPENCODE_EXTRA_FREE_MODELS", "")
    return {item.strip() for item in raw.split(",") if item.strip()}


def _is_free_model(model_id: str, meta: dict[str, Any]) -> bool:
    """Whether a model is free, judged by ID, metadata, local provider, or env."""
    lowered = model_id.lower()
    if "free" in lowered or model_id in FREE_MODEL_ALWAYS:
        return True
    if model_id in _extra_free_models():
        return True
    if _provider_of(model_id) in LOCAL_FREE_PROVIDERS:
        return True
    cost = meta.get("cost")
    if isinstance(cost, dict) and cost:
        return cost.get("input") == 0 and cost.get("output") == 0
    return False


def _is_coding_agent_model(model_id: str, meta: dict[str, Any]) -> bool:
    """Whether a model is fit for a tool-calling coding agent."""
    lowered = model_id.lower()
    if any(token in lowered for token in EXCLUDED_MODEL_TOKENS):
        return False
    return meta.get("tool_call") is not False


def _score_free_model(model_id: str, meta: dict[str, Any]) -> float:
    """Score a free model for coding-agent use; higher scores are better.

    Rewards verified tool-calling and reasoning support, native/free coding
    providers and families, a large context window, and a recent release.
    """
    tool_call = meta.get("tool_call")
    reasoning = meta.get("reasoning")
    context = _metadata_context(meta)
    released = _parse_release_date(_metadata_release_date(meta))

    score = 0.0
    if tool_call is True:
        score += TOOL_CALL_BONUS
    elif tool_call is None:
        # Unknown capability: keep the candidate, just below verified models.
        score += UNKNOWN_TOOL_CALL_BONUS
    if reasoning is True:
        score += REASONING_BONUS

    provider = _provider_of(model_id)
    if provider in PROVIDER_BONUSES:
        score += PROVIDER_BONUSES[provider]
    elif provider in OTHER_PROVIDERS:
        score += OTHER_PROVIDER_BONUS

    lowered = model_id.lower()
    for family, bonus in CODING_FAMILY_BONUSES.items():
        if family in lowered:
            score += bonus
            break

    if context:
        score += min(CONTEXT_SCORE_CAP, (context / 32768) ** 0.5 * 2.5)

    if released:
        age_days = (released - RECENCY_EPOCH).days
        if age_days > 0:
            score += min(RECENCY_SCORE_CAP, age_days / 120.0)

    return round(score, 2)


def get_model_chain(requested_model: str | None = None) -> list[str]:
    """Build the ordered list of free models to try, best live models first.

    Precedence:
      1. ``OPENCODE_FREE_MODELS`` (explicit user override).
      2. Live free models discovered from this machine's ``opencode models``.
      3. ``DEFAULT_FREE_MODELS`` only as a last resort when live discovery fails
         or yields zero free models.
    The requested model, when supplied, always leads the chain.
    """
    env_chain = os.environ.get("OPENCODE_FREE_MODELS", "").strip()
    if env_chain:
        chain = [m.strip() for m in env_chain.split(",") if m.strip()]
    else:
        chain = []
        try:
            live = list_free_models()
        except Exception:  # noqa: BLE001 - live discovery must never break execution
            live = {"status": "error"}
        if live.get("status") == "ok":
            chain = list(live.get("default_chain") or [])[:MAX_CHAIN_CANDIDATES]
        if not chain:
            chain = list(DEFAULT_FREE_MODELS)

    if requested_model:
        req = requested_model.strip()
        return [req] + [m for m in chain if m != req]
    return chain


def parse_ndjson_events(stdout: str) -> dict[str, Any]:
    """Parse `opencode run --format json` NDJSON output into a concise summary."""
    session_id: str | None = None
    text_parts: list[str] = []
    tools_used: list[dict[str, Any]] = []
    errors: list[str] = []
    total_cost = 0.0
    last_tokens: dict[str, Any] = {}

    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue

        if not session_id and event.get("sessionID"):
            session_id = event["sessionID"]

        etype = event.get("type")
        part = event.get("part") or {}

        if etype == "text" and isinstance(part.get("text"), str):
            text_parts.append(part["text"])
        elif etype == "tool_use":
            state = part.get("state") or {}
            tool_entry: dict[str, Any] = {
                "tool": part.get("tool") or part.get("type") or "unknown",
                "status": state.get("status"),
            }
            tool_input = state.get("input") or {}
            if isinstance(tool_input, dict):
                if "path" in tool_input:
                    tool_entry["path"] = tool_input["path"]
                elif "filePath" in tool_input:
                    tool_entry["path"] = tool_input["filePath"]
                elif "command" in tool_input:
                    cmd_str = str(tool_input["command"])
                    tool_entry["command"] = cmd_str[:160]
            tools_used.append(tool_entry)
        elif etype == "step_finish":
            if isinstance(part.get("cost"), (int, float)):
                total_cost += float(part["cost"])
            if isinstance(part.get("tokens"), dict):
                last_tokens = part["tokens"]
        elif etype == "error":
            err_msg = event.get("error") or event.get("message") or json.dumps(event)
            errors.append(str(err_msg))

    return {
        "session_id": session_id,
        "response": "\n".join(p.strip() for p in text_parts if p.strip()),
        "tools_used": tools_used,
        "errors": errors,
        "cost": total_cost,
        "tokens": last_tokens,
    }


def run_opencode(
    task: str,
    workdir: str,
    model: str | None = None,
    session_id: str | None = None,
    agent: str | None = None,
    files: list[str] | None = None,
    strict_model: bool = False,
    timeout: int = 540,
) -> dict[str, Any]:
    """Run a task in OpenCode with automatic free-model fallback."""
    try:
        oc_bin = find_opencode_bin()
    except FileNotFoundError as exc:
        return {"status": "error", "error": str(exc)}

    workdir_path = Path(workdir).expanduser().resolve()
    if not workdir_path.is_dir():
        return {
            "status": "error",
            "error": f"Working directory does not exist: {workdir_path}",
        }

    models_to_try = [model.strip()] if (model and strict_model) else get_model_chain(model)
    attempts: list[dict[str, Any]] = []

    for candidate_model in models_to_try:
        effective_task = (
            f"Target working directory: {workdir_path}\n"
            f"All relative file paths and commands must operate inside {workdir_path}.\n\n"
            f"{task}"
        )
        cmd = [
            oc_bin,
            "run",
            "--standalone",
            "--auto",
            "--format",
            "json",
            "-m",
            candidate_model,
        ]
        if session_id:
            cmd.extend(["--session", session_id])
        if agent:
            cmd.extend(["--agent", agent])
        for fpath in files or []:
            cmd.extend(["-f", fpath])
        cmd.append(effective_task)

        proc_env = os.environ.copy()
        proc_env["PWD"] = str(workdir_path)

        try:
            proc = subprocess.run(
                cmd,
                cwd=str(workdir_path),
                env=proc_env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            attempts.append({"model": candidate_model, "error": f"Timed out after {timeout}s"})
            continue
        except Exception as exc:  # noqa: BLE001
            attempts.append({"model": candidate_model, "error": str(exc)})
            continue

        parsed = parse_ndjson_events(proc.stdout)
        has_output = bool(parsed["response"] or parsed["tools_used"])

        if proc.returncode == 0 and has_output and not parsed["errors"]:
            return {
                "status": "ok",
                "model_used": candidate_model,
                "workdir": str(workdir_path),
                "session_id": parsed["session_id"],
                "response": parsed["response"],
                "tools_used": parsed["tools_used"],
                "cost": parsed["cost"],
                "tokens": parsed["tokens"],
                "attempts": attempts,
            }

        err_detail = (
            "; ".join(parsed["errors"])
            or proc.stderr.strip()
            or f"exit code {proc.returncode}, empty output"
        )
        attempts.append({"model": candidate_model, "error": err_detail[:500]})

    return {
        "status": "error",
        "workdir": str(workdir_path),
        "error": "All candidate free models failed.",
        "attempts": attempts,
    }


def list_free_models(provider_filter: str | None = None) -> dict[str, Any]:
    """List and rank free tool-calling models currently available in OpenCode."""
    try:
        oc_bin = find_opencode_bin()
    except FileNotFoundError as exc:
        return {"status": "error", "error": str(exc)}

    try:
        proc = subprocess.run(
            [oc_bin, "models"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "error", "error": f"Failed to list models: {exc}"}
    if proc.returncode != 0:
        return {"status": "error", "error": proc.stderr.strip() or "Failed to list models"}

    metadata = load_model_metadata_cache()
    prefix = f"{(provider_filter or '').strip().lower()}/" if (provider_filter or "").strip() else ""
    seen: set[str] = set()
    ranked: list[dict[str, Any]] = []

    for raw_line in proc.stdout.splitlines():
        model_id = raw_line.strip()
        if not model_id or "/" not in model_id or model_id in seen:
            continue
        if prefix and not model_id.lower().startswith(prefix):
            continue
        seen.add(model_id)

        meta = metadata.get(model_id) or {}
        if not _is_free_model(model_id, meta) or not _is_coding_agent_model(model_id, meta):
            continue

        ranked.append(
            {
                "id": model_id,
                "tool_call": meta.get("tool_call"),
                "reasoning": meta.get("reasoning"),
                "context": _metadata_context(meta),
                "release_date": _metadata_release_date(meta),
                "score": _score_free_model(model_id, meta),
            }
        )

    ranked.sort(key=lambda entry: (-entry["score"], entry["id"]))
    free_model_ids = [entry["id"] for entry in ranked]

    return {
        "status": "ok",
        "recommended_top": free_model_ids[:RECOMMENDED_TOP_N],
        "default_chain": free_model_ids[:MAX_CHAIN_CANDIDATES],
        "free_models": ranked,
        "free_model_ids": free_model_ids,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run OpenCode as a free-model execution subagent."
    )
    subparsers = parser.add_subparsers(dest="cmd", required=True)

    run_p = subparsers.add_parser("run", help="Execute a task in OpenCode")
    run_p.add_argument("--task", "-t", required=True, help="Detailed execution instructions")
    run_p.add_argument("--workdir", "-d", default=os.getcwd(), help="Working directory")
    run_p.add_argument("--model", "-m", default=None, help="Preferred free model")
    run_p.add_argument("--session", "-s", default=None, help="Existing OpenCode session ID")
    run_p.add_argument("--agent", "-a", default=None, help="OpenCode agent name")
    run_p.add_argument("--file", "-f", action="append", default=[], help="Attach file(s)")
    run_p.add_argument(
        "--strict-model", action="store_true", help="Do not fall back if --model fails"
    )
    run_p.add_argument("--timeout", type=int, default=540, help="Per-attempt timeout in seconds")

    models_p = subparsers.add_parser("models", help="List free models")
    models_p.add_argument("--provider", "-p", default=None, help="Filter by provider prefix")

    args = parser.parse_args()
    if args.cmd == "run":
        result = run_opencode(
            task=args.task,
            workdir=args.workdir,
            model=args.model,
            session_id=args.session,
            agent=args.agent,
            files=args.file,
            strict_model=args.strict_model,
            timeout=args.timeout,
        )
    else:
        result = list_free_models(provider_filter=args.provider)

    print(json.dumps(result, indent=2))
    return 0 if result.get("status") == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
