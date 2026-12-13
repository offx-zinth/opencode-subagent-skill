# OpenCode Free-Model Subagent

A universal **Agent Skill** and **Antigravity plugin bundle** that turns
[OpenCode](https://opencode.ai) into an execution subagent running on **free
(`$0`) AI models**, while your primary AI stays in charge of reasoning,
architecture, and review.

> **Primary AI = Reasoning / Architecture / Review**
> **OpenCode = Execution on dynamically discovered `$0` free models**

The skill works across Antigravity, Claude Code, Codex, Cursor, OpenCode, or any
tool that supports Agent Skills. The same repository doubles as a portable
Antigravity plugin (MCP server + always-on rule + skill).

---

## What it does

- **Delegates execution.** Code edits, file creation, refactoring, debugging,
  tests, shell commands, and codebase sweeps are handed to OpenCode.
- **Keeps the primary AI as architect/reviewer.** It reasons, investigates,
  specifies exact file paths and acceptance criteria, then verifies the diff and
  runs the tests.
- **Runs on free models only.** Paid models and non-tool-calling models are
  filtered out automatically.
- **Costs nothing to run.** Free models with `cost.input == 0` and
  `cost.output == 0`, `*-free` model IDs, `opencode/big-pickle`, and local
  providers (`ollama/`, `lmstudio/`, `llamacpp/`, `vllm/`) are all treated as
  free.

## Dynamic per-machine free-model discovery

**Every machine has different free models.** Availability changes by user,
region, OpenCode version, and over time. This project therefore **never hardcodes
a model list to run on.** On every new task or session the agent first discovers
what is actually free *on that user's machine*:

```bash
python3 skills/opencode-subagent/scripts/oc_exec.py models
```

That command runs the local `opencode models`, joins it with the local
`models.json` metadata cache, filters to free tool-calling models, and ranks them
by tool-calling support, reasoning, context size, provider, family, and recency.
The agent then passes the strongest free model through `--model` / `model`, while
`oc_exec.py` keeps automatic fallback across the remaining live free models.

A baked-in fallback chain is used **only** when live discovery fails or returns
zero free models.

Discovery also honors `OPENCODE_FREE_MODELS` and `OPENCODE_EXTRA_FREE_MODELS` so
you can pin or extend the free set.

---

## Installation

### 1. Universal Skill CLI

```bash
npx skills add offx-zinth/opencode-subagent-skill
```

### 2. Antigravity plugin

Install straight from the repository:

```bash
agy plugin install https://github.com/offx-zinth/opencode-subagent-skill
```

Or clone it into your Antigravity plugins directory:

```bash
git clone https://github.com/offx-zinth/opencode-subagent-skill \
  ~/.gemini/config/plugins/opencode-subagent
```

The plugin registers an MCP server (`mcp_config.json`), an always-on delegation
rule (`rules/AGENTS.md`), and the skill (`skills/opencode-subagent/`). The MCP
entry uses a **relative path**, so there are no hardcoded user paths.

### 3. Manual skill copy

Copy the skill folder into a location your agent scans:

```bash
# Generic / project-local agents
cp -r skills/opencode-subagent .agents/skills/opencode-subagent

# Claude Code
cp -r skills/opencode-subagent ~/.claude/skills/opencode-subagent
```

---

## Requirements

- **Python 3.8+** (standard library only — no `pip install` needed).
- **OpenCode** installed and authenticated, with at least one free model
  available in `opencode models`.
- `opencode` discoverable via `PATH`, or set `OPENCODE_BIN` to its full path.

`oc_exec.py` locates the binary automatically in `PATH`, `OPENCODE_BIN`,
`~/.opencode/bin/opencode`, `~/.local/bin/opencode`, `/usr/local/bin/opencode`,
`/opt/homebrew/bin/opencode`, and common Windows locations.

---

## Usage

### CLI

```bash
# Discover free models on this machine
python3 skills/opencode-subagent/scripts/oc_exec.py models

# Execute a task on the best free model (auto fallback)
python3 skills/opencode-subagent/scripts/oc_exec.py run \
  --workdir /absolute/path/to/project \
  --model <best_free_model> \
  --task "Fix the failing tests in src/parser.py and run pytest before finishing."

# Continue an existing session with review feedback
python3 skills/opencode-subagent/scripts/oc_exec.py run \
  --workdir /absolute/path/to/project \
  --session <session_id> \
  --task "The edge case for empty input is still wrong; add a test and fix it."
```

### MCP tools

When the plugin's MCP server is active, these tools are available:

| Tool | Purpose |
| --- | --- |
| `opencode_models` | List and rank live free tool-calling models. |
| `opencode_execute` | Run a task in a workdir; returns session id, tools used, response. |
| `opencode_continue` | Continue a session with follow-up directions or fixes. |

### Programmatic use

```python
from oc_exec import run_opencode, list_free_models

print(list_free_models()["recommended_top"])
result = run_opencode(
    task="Add input validation and a unit test.",
    workdir="/absolute/path/to/project",
)
print(result["model_used"], result["session_id"])
```

---

## Environment variables

| Variable | Purpose |
| --- | --- |
| `OPENCODE_FREE_MODELS` | Comma-separated free-model chain to use instead of live discovery, e.g. `opencode/big-pickle,provider/model-free`. |
| `OPENCODE_EXTRA_FREE_MODELS` | Extra comma-separated `provider/model` IDs to treat as free even if their metadata is ambiguous. |
| `OPENCODE_BIN` | Full path to the `opencode` executable. |
| `OPENCODE_MODELS_CACHE` | Full path to OpenCode's `models.json` metadata cache. |

---

## How the pieces fit

```
opencode-subagent-skill/
├── plugin.json                         # Antigravity plugin manifest
├── mcp_config.json                     # Portable MCP server config (relative path)
├── rules/AGENTS.md                     # Always-on Architect & Reviewer delegation rule
├── skills/opencode-subagent/
│   ├── SKILL.md                        # Universal skill instructions
│   └── scripts/
│       ├── oc_exec.py                  # Discovery + execution engine
│       └── opencode_mcp.py             # Zero-dependency MCP stdio server
├── README.md
├── LICENSE
└── .gitignore
```

## How it stays portable

- No absolute user paths anywhere. The MCP server is referenced relatively.
- Binary and cache locations are resolved per-OS and per-user at runtime.
- Free models are discovered live, not hardcoded.
- Python standard library only.

## License

MIT © 2026 offx-zinth
