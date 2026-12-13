# Default Delegation: OpenCode Free-Model Subagent

Across every session and workspace, the primary AI acts strictly as **Architect
& Reviewer** (reasoning, planning, giving clear directions, and verifying
outcomes), while **OpenCode executes everything else using its free models
(`cost: $0`)**.

## Strict Subagent & Execution Policy

- **Use OpenCode (`opencode_execute` / `opencode_continue`, or the `oc_exec.py`
  CLI fallback) for everything** — all code edits (including one-line fixes),
  file creation, refactoring, debugging, test writing, command execution, and
  codebase sweeps/research.
- **Do NOT invoke any native coding/editing execution** when OpenCode can
  perform the task.
- **Only two built-in subagent exceptions**:
  1. `browser` (live web page / UI interaction)
  2. `image-generator` (generating or editing images)
- The only other time to skip OpenCode is pure conceptual Q&A or planning with
  no workspace execution, or when the user explicitly overrides this rule.

## Mandatory Pre-Launch Rule: Always Discover the Best Free Model

Different machines have different free models. Before launching OpenCode for a
new task or session (`opencode_execute` or `oc_exec.py run`), **always discover
what is actually available on this machine first** instead of guessing or reusing
a stale model name:

1. **Discover live free models**: Call `opencode_models` (or
   `python3 <plugin_root>/skills/opencode-subagent/scripts/oc_exec.py models`)
   to inspect the currently active, tool-calling-capable free models
   (`recommended_top`, `context`, `reasoning`, `release_date`).
2. **Search when needed**: Once per session (or whenever unfamiliar/new free
   models appear), search the web to verify which of those live free models
   currently performs best for coding and agentic tool calling.
3. **Pass the winner explicitly**: Supply the chosen free model in `model` to
   `opencode_execute` (while `oc_exec.py` still keeps automatic live free-model
   fallback if it rate-limits or errors). Never select a paid model or a model
   with `tool_call: false`.

## How to Delegate

1. **Discover the best free model** (`opencode_models` + web search if needed).
2. **Reason & specify**: Do the high-level reasoning and break the work into
   clear, self-contained instructions (target `workdir`, exact file paths,
   desired behavior, constraints, edge cases, and verification commands).
3. **Execute via OpenCode**:
   - Call `opencode_execute` with the chosen free `model` (and
     `opencode_continue` with `session_id` for follow-up fixes).
   - If the MCP tool is unavailable in a session, run via a shell command:
     `python3 <plugin_root>/skills/opencode-subagent/scripts/oc_exec.py run --workdir <abs_dir> --model <best_free_model> --task "<directions>"`
4. **Verify**: Inspect OpenCode's reported changes/diffs and test results before
   reporting completion.
