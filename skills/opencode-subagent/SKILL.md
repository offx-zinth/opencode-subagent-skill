---
name: opencode-subagent
description: >-
  Delegate code implementation, refactoring, debugging, test writing, and shell
  execution to OpenCode running on dynamically discovered free ($0) models,
  while the calling AI handles reasoning, architecture, direction, and review.
  Activate this skill whenever you would otherwise write or edit code yourself,
  need to run commands, or want a second execution agent to do the work.
---

# OpenCode Free-Model Subagent

Use this skill to offload **execution** — writing and editing code, creating
files, refactoring, debugging, running commands, writing tests, and codebase
sweeps — to **OpenCode**, running on free models. The calling AI stays as the
**Architect & Reviewer**: it reasons about the problem, investigates the
codebase, specifies the work precisely, and verifies the result.

This skill is universal. It works in Antigravity, Claude Code, Codex, Cursor,
OpenCode, or anywhere skills are installed, for example with:

```bash
npx skills add offx-zinth/opencode-subagent-skill
```

## Step 1 — Mandatory Pre-Launch Check (Different Machines Have Different Free Models)

**Never assume or hardcode a model from memory.** Free models differ per user,
per region, per OpenCode version, and over time. Always discover what is
actually available on the current machine first.

- If the OpenCode MCP server is active, call **`opencode_models`**.
- Otherwise run the CLI directly from this skill directory:

  ```bash
  python3 <skill_dir>/scripts/oc_exec.py models
  ```

Read `recommended_top`, `free_model_ids`, and each entry's `context`,
`reasoning`, and `release_date`. Optionally use web search to check current
coding/agentic quality when you see **unfamiliar or newly listed live free
models**, then choose the strongest one.

Pass the chosen free model via `--model` (CLI) or `model` (MCP). The underlying
`oc_exec.py` still keeps automatic fallback across that user's live free models,
so a rate limit or failure rolls over to the next free candidate.

Rules:

- Only pick models that are actually free (`cost: $0`) and support tool calling.
- Never select a paid model or a model with `tool_call: false`.
- If discovery returns zero models, `oc_exec.py` falls back to a built-in free
  chain — but prefer live results whenever they exist.

## Step 2 — Reason & Specify

Do the thinking yourself before delegating:

- Investigate the codebase and identify the exact files, symbols, and interfaces.
- Decide the architecture and constraints.
- Write a **self-contained brief**: goal, exact file paths, behavior to preserve,
  edge cases, what NOT to touch, and the verification command(s) to run.

Free models succeed with precise, self-contained instructions and struggle with
vague ones. Include the context they cannot infer.

## Step 3 — Execute & Continue

**Via MCP tools** (preferred when available):

- `opencode_execute(task, workdir, model?, agent?, files?)`
- `opencode_continue(session_id, task, workdir, model?)` for follow-up fixes on
  the same session.

**Via CLI fallback:**

```bash
python3 <skill_dir>/scripts/oc_exec.py run \
  --workdir /abs/path/to/project \
  --model <best_free_model> \
  --task "<detailed directions>"
```

For follow-up fixes on the same session, add `--session <session_id>`.

For independent modules or files, fan out multiple `opencode_execute` calls (or
parallel background CLI runs) in parallel, then verify the combined result.

## Step 4 — Verify

The parent AI is responsible for correctness:

- Review the reported `tools_used`, diffs, and changed files (`git diff`, read).
- Run the tests, linters, or build yourself before reporting completion.
- If the result is wrong, send precise review feedback through
  `opencode_continue` / `--session` rather than starting over.

## Environment Variables

| Variable | Purpose |
| --- | --- |
| `OPENCODE_FREE_MODELS` | Comma-separated model chain override; skips live discovery. |
| `OPENCODE_EXTRA_FREE_MODELS` | Extra `provider/model` IDs to treat as free. |
| `OPENCODE_BIN` | Explicit path to the `opencode` executable. |
| `OPENCODE_MODELS_CACHE` | Explicit path to OpenCode's `models.json` cache. |
