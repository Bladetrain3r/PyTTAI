# PyTTAI Technical Brief

**Reflects**: the current development snapshot (features through v0.2.6
plus subsequent output handling, logging, tests, token budgeting and `:r`)
**Companions**: `Roadmap.md` (direction), root `CHANGELIST` (per-version
worklog), `Pychat/lmchat/docs/slash-colon-spec.md` (operator grammar)

## What PyTTAI Is

PyTTAI is a shell supplement with an interactive mode. The host shell
handles automation. PyTTAI handles model selection, conversation context
and explicit AI requests. Both interactive and `-c` input use
`ChatController.process_input`.

## Component Map

```
Pychat/
├── main.py                     Entry point: argparse, interactive loop,
│                               non-interactive (-c) dispatch
└── lmchat/
    ├── core/
    │   ├── chat.py             ChatController - orchestrates everything:
    │   │                       provider setup, builtin commands, streaming,
    │   │                       result rendering, pipeline execution
    │   ├── parser.py           Slash-colon statement tokenizer/parser +
    │   │                       script preprocessing (comments, continuation)
    │   ├── logger.py           Structured diagnostics
    │   ├── providers.py        LLMProvider ABC + implementations +
    │   │                       ProviderManager registry
    │   ├── controllers.py      Clipboard/File/Session/Command controllers
    │   └── models.py           CommandResult, Conversation, Message, Config
    ├── features/               Plugin modules; register_commands(chat)
    │   ├── clipboard.py        /paste (text + image clipboard)
    │   ├── file_input.py       /file (text + vision + list input)
    │   └── file_ops.py         /ls, /find, /persist
    ├── config/                 config_example.json
    └── docs/                   Spec, reference docs, archived roadmaps
```

Startup flow: `main.py` builds a `ChatController` (loads
`~/.pyttai/config.json`, registers providers and builtin commands),
constructs and tests configured providers, tests the active provider again
(skippable with `-a`), registers feature modules, then enters either the
interactive loop or command mode. `-a` does not skip provider setup tests.

## Provider Layer

`LLMProvider` interface: `test_connection() -> bool`,
`stream_completion(messages, **kwargs) -> Generator[str]`,
`get_models() -> Optional[List[Dict]]`.

Implementations sit on the official SDKs:

| Provider type(s) | Class | SDK | Notes |
|---|---|---|---|
| `lmstudio`, `ollama`, `xai`, `openai_compatible` | `OpenAICompatibleProvider` (+subclasses) | `openai` | Chat Completions API; `/v1` auto-appended for old configs |
| `openai` | `OpenAIProvider` | `openai` | Responses API (`gpt-5.5` default); uses `max_output_tokens`, skips `temperature` for reasoning models |
| `claude`, `anthropic` | `ClaudeProvider` | `anthropic` | Messages API (`claude-opus-5-5` default); adaptive thinking; converts OpenAI-style image blocks |
| `gemini`, `google` | `GeminiProvider` | `google-genai` | `gemini-4-hydrogen` default; system instruction, role and image conversion |

Conventions:
- **Keys**: provider config `api_key` first, then env vars
  (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `XAI_API_KEY`,
  `GEMINI_API_KEY`/`GOOGLE_API_KEY`).
- **Message format**: OpenAI chat-completions shape is the internal
  lingua franca; non-OpenAI providers convert at their boundary.
- **Missing SDKs degrade per-provider** with an actionable error rather
  than crashing startup.
- SDK typed exceptions propagate out of `stream_completion`; the
  streaming layer catches and renders them.
- Monthly SDK and model-catalogue review, including retired-model
  archival to `providers/legacy`: `Pychat/lmchat/docs/provider-maintenance.md`.

## Core Conventions (the contracts that matter)

**CommandResult everywhere.** Every command handler returns a
`CommandResult` (`success`, `format`, `content` | `error`/`code`/
`suggestion`), `None` (pure side effect), or `False` - which is the
session-exit signal ONLY. Never return a raw `send_message`/`send_image`
bool from a handler: `False` would quit the app.

**stdout/stderr split.** One renderer (`ChatController.render_result`)
prints success content to stdout; errors, suggestions, and progress
chatter go to stderr. This keeps `python3 main.py -c script.ptt > out`
clean. Startup banners are already stderr.

**Diagnostics.** `lmchat.core.logger` writes structured stdlib logging
records with UTC timestamps to `~/.pyttai/pyttai.log` by default; `logging`
config selects the level and file or syslog destination. `-q` suppresses
routine stderr status messages only in non-interactive mode.

**Streaming + history hygiene** (`ChatController._stream_and_record`):
- Streams chunks to stdout, records the assistant turn on success.
- Empty response -> explicit warning, user turn popped.
- Exception with no output -> error printed with provider name, user
  turn popped (prevents a rejected payload from re-failing every
  subsequent turn). Partial output is kept.

**Image pipeline**:
- Inputs >5MB base64 are downscaled via Pillow (1568px long edge,
  JPEG q85); >10MB without Pillow is refused with guidance.
- Stored history keeps full payloads, but `get_messages_for_api`
  substitutes `[image omitted from history]` for all but the most
  recent image - the latest stays live for follow-ups.

**Line classification.** Slash commands use `parse_statement`. Chat uses
`parse_chat_statement`, which preserves the text before the first registered
operator. Unknown colon words in that prefix stay literal. Double quotes
and paired single backticks protect operator examples in chat.

**Operators.** `:ai` and `:ai@provider` stream stateless responses.
`:r path` writes UTF-8 text within the configured workspace boundary,
displays the result if needed and passes the value on. Text pipes verbatim.
DATA uses its plain rendering when supplied, otherwise pretty JSON.
Chat and prompted commands can supply the initial streamed response.
Provider registration currently tests connections at startup. A named
`:ai@provider` can also resolve a configured provider on demand.

**Invocation forms**: `/file path` = cat (images return MIME metadata,
never base64 to the terminal); `/file path prompt` = chat-coupled turn
with full history; `/file path :ai prompt` = stateless pipeline.

**Token tracking**: providers expose `last_usage` after each stream
(Anthropic final-message usage, OpenAI-compat `stream_options
include_usage` - disable with `track_usage: false` for servers that
reject it, Gemini `usage_metadata`). `ChatController._record_usage`
appends to session memory and `~/.pyttai/tokens.csv`
(timestamp,provider,model,tokens_in,tokens_out); `/tokenuse` reports
session totals. `token_log: false` disables the file.

**Reasoning config**: optional `"reasoning": "off"|"low"|"medium"|"high"`
per provider (top-level applies to the default provider). Claude maps
any on-value to adaptive thinking; OpenAI/xAI send `reasoning_effort`;
Gemini sets `thinking_config` (0 budget for off, dynamic otherwise).
Unset = parameter omitted entirely.

## Configuration

`~/.pyttai/config.json` (or `config_path` argument). Top-level keys
(`base_url`, `model`, `max_tokens`, `temperature`, `system_prompt`,
`max_conversation_length`) define the implicit default LM Studio
provider; the `providers` map adds named providers with `type` selecting
the class from `ProviderManager.PROVIDERS`. `/config key=value` supports
nested dotted keys (`providers.claude.model=...`) and persists
immediately. Provider objects are initialized at startup, so restart after
changing their settings. `active_provider` selects the startup provider if
it connected successfully. Otherwise the first connected provider can
remain active. This can route context and file data to an unintended
provider. Anthropic and Gemini may receive inputs for token counting
before generation. A budget rejection cannot undo that transmission.

The 0.3.0 design separates provider registration from connection. Resolve
the requested destination before every remote operation and fail when
unavailable. See [Roadmap.md](Roadmap.md) for the target CLI and tests.

## Execution Modes

| Mode | Invocation | Notes |
|---|---|---|
| Interactive | `python3 main.py` | readline history where available |
| Command | `-c "/file x.md summarise"` | single command |
| stdin | `-c -` | newline-separated commands |
| Script | `-c script.ptt` | one command/message per line |

Flags: `-v` verbose, `-a` skip the additional active-provider test,
`-q` suppress routine status in non-interactive mode.

### Planned process status mapping (0.3.1)

Use the [exit-code contract](Roadmap.md#exit-code-contract) at the CLI
boundary. Carry the structured outcome separately from the session
continue/quit flag. Preserve the first failure across chat, prompted
commands, pipelines and startup. Translate `CommandResult.code` once.
Never classify failures by parsing stderr.

- Keep argparse usage errors at 2. Split unknown provider selection (2)
  from a configured provider failing at request time (4). Today both can
  surface as `PROVIDER_ERROR`.
- Preserve `TOKEN_BUDGET` (3) through the abort path. A missing required
  preload also returns 3. An optional preload warning leaves status alone.
- Classify workspace escape as 2 even on a redirect. Distinguish reading
  a missing persist source (2) from failing to write its destination (5).
- Reserve 1 for unexpected or unclassified failures. Require a test for
  every new error code. Exercise all classes with fake providers and
  check that quiet mode changes no status and later statements never run.

## Planned decision providers

Design during 0.3.0 provider registration, implement with `:decide` in
0.3.5. Expose a decision operation taking input text, ordered candidates
and an optional instruction. Describe support independently of chat.
A fixed classifier advertises its vocabulary and any restrictions on
instructions. Validate compatibility before requesting a decision.

Native System One adapters can decode a structured selection or index
using the declared backend format and the original candidate order.
Check bounds and membership. A generator can use constrained decoding or
an explicitly configured prompt-based adapter. Validate the complete
choice on every path using the [operator contract](Pychat/lmchat/docs/slash-colon-spec.md#bounded-decisions).
Do not assume every chat provider implements decisions. Keep input content
out of diagnostics and preserve typed failures through the CLI boundary.

### Local decision trial

Ollama inventory checked 2026-12-21. These are candidates for evaluation.
The names alone establish neither protocol support nor quality.

| Local tag | Observed digest prefix |
|---|---|
| `nimble:latest` | `24e550a16a70` |
| `hf.co/cosetoenor/decider-2b-GGUF:latest` | `db2217d471c8` |

1. Verify each model's template, required interface and supported choices.
   Record the full digest, adapter and settings for each run. Flag an
   incompatible model explicitly. Never silently substitute a different one.
2. Prepare the same labelled synthetic tickets for both models before
   inference. Include clear examples, ambiguous cases with `unknown` and
   ticket text resembling instructions. Repeat with reversed label order.
3. Run one model at a time when the shared GPU is free. Record raw valid
   choices, rejected responses, errors, abstentions and elapsed time.
   Report valid choices / all trials and correct choices / all trials,
   including changes after reordering. A valid label can still be wrong.
   Keep live inference out of the default test suite.

## Testing Approach

The `Pychat/tests/` unittest suite covers redirects, clipboard handling, logging,
provider responses, and token budgeting with mocks. From `Pychat`, run
`python3 -m unittest discover -s tests`. Install `requirements.txt` first;
tests do not require provider API keys.

## Known Limitations

- `process_input` reports whether to continue the session. The CLI can exit
  zero after parse and write errors. Propagating statement status is planned.
- `-c` guesses whether an argument is a path and applies script preprocessing.
  Both `-c -` and implicit piped input can execute commands. Planned `-f`
  separates trusted scripts from statements and raw `/stdin` data.
- Chains stop on failure today. `:rr` and `:decide` are planned for 0.3.
- Debug result logging can include payloads. Quiet mode hides some missing
  context warnings. Text reads fall back to Latin-1 on invalid UTF-8.
- `:r` writes directly to the destination. Streaming can expose partial
  results before failure and incomplete chat turns can remain in history.
- `/file` list input supports text files, not multimodal lists.
- Backslash continuation works in scripts (`-c` file/stdin); interactive
  continuation is not implemented.
- Local-provider vision pending a post-downscale retest.
- No pyproject.toml/packaging; path manipulation in main.py.

## Out of Scope Here

The AI community workspace concept is a separate initiative with its own
future planning - deliberately not part of this brief or the roadmap.
