# PyTTAI — AI for your shell
#### Development snapshot

PyTTAI (Python Text Terminal with AI) is a shell supplement with an
interactive mode. Try a prompt at the terminal, reuse it in a script and
let your shell handle loops, scheduling and other programs.

From `Pychat/` with a configured provider, try the same statement both ways.

```sh
python3 main.py -q -c 'Produce a static HTML page explaining LLMs :r Tutorial.html'
```

In an interactive session started with `python3 main.py`, enter the following statement.

```text
Produce a static HTML page explaining LLMs :r Tutorial.html
```

Both forms display the reply and overwrite `Tutorial.html` with the model's
response. See [non-interactive use](#non-interactive-use) for scripting limits.

### Core Principles

**Provider choice matters.** Chat, prompted commands, `/paste` and `:ai`
can send content to a model. Each new CLI process starts with fresh
conversation history. Stateless `:ai` still includes configured system context.

**Current privacy limits.** Startup tests configured providers, even for
local commands. If the selected local provider fails, PyTTAI can continue
with a connected hosted provider. That provider may receive file contents
and preloaded context during token counting or generation. For local-only
work, configure only local endpoints. Avoid sensitive inputs with verbose
logging. Debug logs can contain results and `/config` can echo assigned values.

**Transient unless persisted.** Conversation history is in memory unless you
save it with `/persist@context`. Use `/persist <file>` to copy an artifact to
the sessions directory. In a disposable container, mount that directory to
retain saved data; ordinary standalone files remain on disk.

## Dependencies
### Prerequisites
- Python 3.10+
- For local models: LM Studio, Ollama, or any OpenAI-compatible API server

### Python Modules
Providers are built on the official SDKs:
- `anthropic>=0.78.0` (Claude)
- `openai>=1.66.0` (OpenAI Responses API; LM Studio/Ollama/xAI use compatible Chat Completions)
- `google-genai>=2.0.0,<3.0.0` (Gemini; avoids the SDK 3.x breaking changes and preserves Python 3.10 support)
- `pyperclip>=1.8.2` (clipboard text)
- `Pillow>=13.0.0` (image clipboard/resizing; installed by the requirements file)

On Linux, clipboard image access also requires a system clipboard utility such
as `xclip` (X11) or `wl-clipboard` (Wayland).

API keys can be set per provider in config, or via the conventional environment
variables: `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `XAI_API_KEY`, and
`GEMINI_API_KEY` (or `GOOGLE_API_KEY`).

## Setup
On first run, PyTTAI creates `~/.pyttai/config.json` (or
`%USERPROFILE%\.pyttai\config.json`) with a default LM Studio endpoint at
`http://localhost:1234` and model `local-model`. Start the server and load a
model, then set `model` to its identifier. Alternatively, create the config
before starting. Below is an example with multiple local and cloud providers;
use model IDs available to your accounts and remove providers you do not use.
Each configured provider is tested at startup.

```json
{
  "base_url": "http://localhost:1234",
  "model": "gemma-3-4b-it-qat",
  "max_tokens": 4096,
  "temperature": 0.7,
  "system_prompt": "You are a helpful assistant.",
  "providers": {
    "claude": {
      "type": "claude",
      "model": "claude-opus-5-5",
      "max_tokens": 4096
    },
    "gpt": {
      "type": "openai",
      "model": "gpt-5.5",
      "max_tokens": 4096
    },
    "grok": {
      "type": "xai",
      "model": "grok-4"
    },
    "gemini": {
      "type": "gemini",
      "model": "gemini-4-hydrogen"
    },
    "local": {
      "type": "lmstudio",
      "base_url": "http://localhost:1234",
      "model": "gemma-3-4b-it-qat",
      "timeout": 60.0
    },
    "ollama": {
      "type": "ollama",
      "base_url": "http://localhost:11434",
      "model": "llama3.2",
      "timeout": 120.0
    }
  }
}
```

The example omits API keys so environment variables are used. A nonempty
`api_key` in a provider config takes precedence over its environment variable;
do not leave placeholder values in the config.

Optional config keys: `reasoning` (`off`/`low`/`medium`/`high`, per provider or
top-level), `active_provider`, `max_conversation_length`, `token_log` (default
true), `track_usage` (default true), `file_skip_missing` (default false),
`context_file` (list of absolute paths whose contents are appended to
`system_prompt` - or become the system prompt if none is set; re-read live when
edited, and applied on every turn including `:ai` pipelines), `workspace_root`
(absolute path; when set, file commands cannot read/write outside it - off by
default standalone, auto-set to `/workspace` in a container), and `logging`
(`level` plus `destination`, defaulting to `INFO` and `file`; logs go to
`~/.pyttai/pyttai.log`, or use `"destination": "syslog"` and optional
`syslog_address` such as `/dev/log`).
`/config key=value` saves changes, but provider instances are created at
startup; restart to apply provider configuration changes.

### Token budgeting

Before each chat or `:ai` request, PyTTAI counts the whole input, including
system/context files and any history sent. Anthropic and Gemini use their
token-count endpoints when available; other providers, or a failed count,
use a rough four-characters-per-token text estimate. Gemini counts the system
instruction as content because its count endpoint does not accept a system
instruction. The heuristic excludes images, so it can underestimate multimodal
requests. `/tokenuse` shows the latest pre-send count and whether it came from
the provider or the heuristic, separately from actual reported usage.

`token_warn_threshold` defaults to 8000 input tokens; set it to 0 to disable
the warning. Above the threshold, an interactive terminal offers proceed,
truncate the latest input's text, or cancel. Truncation leaves history, system
context, and images intact, and cancels if those alone exceed the threshold.
In command mode or without a terminal, `token_noninteractive_policy` defaults
to `"warn-and-proceed"`; set it to `"abort"` to stop the script with exit
status 1 instead. Warnings go to stderr.

To enable conversation summarization, set `"autocompact": true` and
`"context_token_limit"` to the model's total context window in tokens, either
at the top level or in the provider configuration. It is disabled by default.
When the input reaches the context window less a reserve of the larger of 25%
or 4000 tokens (capped at half the window for small contexts), older visible
conversation turns are summarized before the new turn. The summary replaces
those turns in the conversation and its provider usage is logged normally.
If the summary cannot fit, fails, or does not reduce the context enough to
leave room for the configured response limit, history is left unchanged and a
warning is emitted. A failed subsequent request with no output also restores
the original history. Stateless `:ai` pipelines are not compacted. The
configured window and estimates are not a guarantee that a provider will
accept a request.

Install dependencies (a venv is recommended):
```bash
cd Pychat
pip install -r requirements.txt
python3 main.py
```

To build the container, start in `Pychat`. The Dockerfile requires a
`config.json` in the build context. The supplied example contains no keys;
customize its models and endpoints before building, and do not bake secrets
into the image.

```bash
cp -i lmchat/config/config_example.json config.json
docker build -t pyttai:latest .
mkdir -p sessions
docker run -it --rm \
  --mount "type=bind,src=$(pwd),dst=/workspace,readonly" \
  --mount "type=bind,src=$(pwd)/sessions,dst=/home/pyttai/.pyttai/sessions" \
  pyttai:latest
```

The workspace mount supplies files to `/file`, `/ls`, and `/find`; the
sessions mount retains `/persist` artifacts and saved conversations. Ensure the
sessions directory is writable by the container's `pyttai` user. Pass cloud
keys with Docker's `-e VARIABLE_NAME` option. A server on the host needs an
address reachable from the container: `localhost` inside it refers to the
container itself. The default container workspace boundary is `/workspace`.

This interactive Docker example mounts the workspace read-only. For
`:r`, mount a writable output directory inside `/workspace` and target
that directory. The current startup script does not forward CLI arguments.

## Commands

| Command | Aliases | What it does |
|---|---|---|
| `/file <path\|[list]> [prompt]` | `/f`, `/read` | Read a file (or list of files). Bare = show it; with a prompt = send to AI in conversation; with `:ai` = pipeline. |
| `/paste [prompt]` | `/p`, `/clip` | Send clipboard contents (text or image). |
| `/ls [pattern]` | `/dir` | List files; globs like `*.py`, `**/*.log`; a bare directory lists its contents. |
| `/find <pattern> [dir]` | | Recursively find files by name (bare words match as substrings; globs honoured). |
| `/persist <file> [name]` | | Copy a file to `~/.pyttai/sessions`. |
| `/persist@context [name]` | | Save the current conversation for later retrieval. |
| `/sessions` | | List saved conversations. |
| `/restore <name>` | | Load a saved conversation. |
| `/provider [switch NAME]` | | List providers, or switch the active one. |
| `/model` | `/m` | List available models for the active provider. |
| `/config [key=value]` | | Show config, or set a key (nested: `providers.claude.model=...`). |
| `/tokenuse` | `/tokens` | Show token usage this session (also logged to `~/.pyttai/tokens.csv`). |
| `/clear` | `/c` | Clear conversation history. |
| `/help` | `/h`, `/?` | List commands. |
| `/exit` | `/quit`, `/bye` | Quit. |

`/p` resolves to `/paste`; use `/provider` in full to manage providers.

## Operators

Operators chain off a command or chat prompt with `:`. They use the preceding
output as input. A plain prompt and a command with a prompt use conversation
history; `:ai` runs a separate, stateless request.

| Operator | What it does |
|---|---|
| `:ai [prompt]` | Send the preceding output (plus optional prompt) to the **current** provider. Stateless - it does not join or read the conversation. |
| `:ai@provider [prompt]` | Same, but via a named provider for this segment only (transient). |
| `:r <path>` | Write the preceding output to a UTF-8 file (overwrite), display it, and pass it on. Quote paths containing spaces. |

A successful `:r` prints the resolved path to stderr unless quiet mode is active.
To discuss an operator literally in chat, use double quotes or inline code.
In Bash and PowerShell, single-quote the outer argument to preserve
backticks. Here is a Bash example.

```bash
python3 main.py -c 'Explain `example :r file.txt` :r explanation.txt'
```

For a text input path containing spaces, use the list form
`/file ["my notes.txt"]`. Use forward slashes in Windows list paths
because Python list literals interpret backslash escapes.

The `@` selector also selects command variants such as `/persist@context`.
Append (`:rr`) and [bounded decisions](Pychat/lmchat/docs/slash-colon-spec.md#bounded-decisions)
(`:decide`) are planned. Branching belongs in the calling shell.

### Getting started
```
/file document.txt summarise this for me
/file notes.md :ai one-line summary
/file notes.md :ai one-line summary :r summary.txt
Generate a short HTML tutorial :r tutorial.html
/file ["a.py", "b.py"] where do these differ?
/ls **/*.py :ai which looks riskiest to refactor?
/paste give me a bash one-liner for this
/provider switch claude
/persist@context worklog
/exit
```

## Non-interactive use

PyTTAI runs as a pipeline component: status goes to stderr, results to stdout, so
output redirects and pipes cleanly. Pass a command string, `-` for stdin, or a
`.ptt` script path. Add `-q`/`--quiet` to suppress routine status messages in
non-interactive mode; result output and errors remain on their usual streams.

```bash
# command string
python3 main.py -c "/file report.md :ai summarise" > summary.txt

# quiet status output, retaining result output
python3 main.py -q -c "/file report.md :ai summarise" > summary.txt

# trusted commands on stdin
echo "What is this?" | python3 main.py -c -

# script file
python3 main.py -c pipeline.ptt
```

**Current scripting limits**

- Both `-c -` and piping into PyTTAI without flags can execute input as
  instructions. Feed only trusted statements. For logs or diffs, save the
  data first and use `/file path :ai summarise`.
- `-c` treats an existing path as a script. A missing script path can
  become a prompt. A leading `#` can cause a prompt to be skipped.
- Parse and write errors can return zero and scripts can continue after
  failures. Check stderr and verify fresh artifacts. Streams can be partial
  and `:r` overwrites in place. Keep a separate copy of important files.

The [planned exit-code contract](Roadmap.md#exit-code-contract) starts
with 0.3.1. Current builds still return 1 for budget aborts and can
return 0 on errors. Avoid using the proposed codes for automation yet.

**Planned migration.** The [roadmap](Roadmap.md) reserves `-c` for one
statement and moves trusted scripts to `-f script.ptt` or `-f -`. Raw
data will use `/stdin`. These new forms are unavailable in this checkout.

A `.ptt` script: `/commands` start a line, `#` lines are comments, and a trailing
`\` continues a statement onto the next line. Plain lines are chat messages.
```ptt
# Discuss a spec, save the conversation, then review it statelessly
/provider switch claude
/file design.md Draft an implementation plan from this spec
/persist@context design-review
/file design.md :ai@gpt Draft an implementation plan from this spec :ai@claude Review and tighten the plan
```

## Other References
- [Using PyTTAI to review PyTTAI](examples/README.md) — collect a test inventory, reproduce a CLI bug and check a model review
- `Roadmap.md` - authoritative roadmap and current state
- `CHANGELIST` - per-version worklog
- `TECHNICAL_BRIEF.md` - architecture and conventions
- `Pychat/lmchat/docs/slash-colon-spec.md` - the command/operator grammar,
  including planned operators

## License
MIT License for now. Download and use implies no warranty of fitness for purpose;
use is at your own risk.

## Contributing
Found a bug? Log an issue with reproduction steps. Collaboration is invite-only
while the project matures, but forks and reuse of the ideas are welcome.
