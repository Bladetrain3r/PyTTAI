# PyTTAI roadmap

**PyTTAI is a shell supplement with an interactive mode.** The host shell
owns automation. PyTTAI owns AI interaction.

This is the authoritative plan. The root [CHANGELIST](CHANGELIST) tracks
individual tasks. See the [README](README.md) for commands that work today,
the [technical brief](TECHNICAL_BRIEF.md) for implementation details and the
[operator specification](Pychat/lmchat/docs/slash-colon-spec.md) for grammar.
Older roadmaps under `Pychat/lmchat/docs/` are historical.

## What 1.0 should feel like

A developer can try a prompt interactively, put the same statement in a
script, and run it unattended. The caller can choose a provider, supply data,
collect the result and tell whether the operation succeeded. Switching from
a local model to a hosted one should require a deliberate choice.

Today, from `Pychat/` with a configured provider, the shell can supply a file
and PyTTAI can review it and save the answer.

```sh
git diff > changes.diff
python3 main.py -q -c '/file changes.diff :ai Review these changes :r review.md'
```

The proposed 1.0 workflow also accepts the diff directly. The executable
name and `/stdin` syntax below are **proposed**.

```sh
git diff | pyttai -q -c '/stdin :ai Review these changes :r review.md'
```

The diff might contain a line like `/exit` or `:r example.txt`. Those bytes
belong to the diff. Only the statement supplied via `-c` directs execution.

## Design decisions

- Keep loops, variables, scheduling, process control and general text
  processing in the host shell. Add a PyTTAI primitive when it makes an AI
  workflow easier to compose across shells.
- Keep model use explicit. Chat and prompted commands use conversation
  history. `:ai` starts a stateless request with configured system context.
  Document which provider receives each input, including preloaded files.
- Keep instructions separate from data. Preserve `-c -` for trusted statement
  streams. Raw stdin needs a separate, explicit entry point.
- Keep results on stdout and progress and errors on stderr. Quiet mode
  suppresses routine messages. A caller must be able to detect failure even
  after a partial response has streamed.
- Write files and save conversations only on explicit request. Respect
  workspace boundaries and document overwrite, append and persistence rules.
- Drop Sequai from the plan. Users already compose workflows in their shell
  and in reviewed `.ptt` files. Model responses remain data.

## Development snapshot

The current line supports interactive chat, `-c` commands, scripts, local and
hosted providers, streaming, file and clipboard inputs, image handling,
context preload, token budgeting, optional compaction and session restore.
`:ai`, `:ai@provider` and `:r` work today. A plain prompt can feed a chain.

The command result distinguishes SUCCESS, NOTHING and ERROR. The CLI can
still exit zero after a parse or write error. Startup can also contact
providers for local work. The unittest suite covers redirects, clipboard,
logging, provider responses and token budgeting. These are development
milestones, not release declarations.

## Proposed delivery order

### 0.3 — Shell composition

1. **Report execution outcomes.** Separate the interactive continue/quit
   signal from statement status. Test the actual process exit code, stdout,
   stderr and files. A failed write or malformed statement must be visible
   to the caller. Keep the interactive session usable after an error.
2. **Accept raw input.** Prototype `/stdin` for UTF-8 text. Read once,
   preserve line breaks and apply the existing input budget before sending.
   Reject conflicting uses of stdin. Test empty input, invalid encoding,
   multiline diffs and text that resembles commands.
3. **Complete data operators.** Add `:rr` for append and `:i` for an explicit
   file read within a chain. Apply the same path checks as `:r` and `/file`.
   Specify newline handling and what remains on disk after failures.
4. **Complete conditional execution.** Implement `:s` and `:ss` using the
   running result in the operator specification. NOTHING skips both.
   Cover recovered errors, skipped branches and failures after partial output.
5. **Test real invocations.** Use a local streaming fixture with no API keys.
   Exercise a command string, trusted stdin, a script file and raw input.
   Check that interactive and scripted runs interpret the same statement
   consistently.

Proposed exit policy for review before implementation: SUCCESS and NOTHING
exit zero. An unrecovered ERROR exits nonzero. A handled failure takes the
recovery result. For multiline scripts, decide whether to stop at the first
unrecovered error or continue and remember it. A later success must never
silently erase an earlier unhandled failure.

### 0.4 — Installation and configuration

- Package a `pyttai` executable. Verify installation in a clean environment.
- Defer provider connections until needed so local commands work offline.
  Keep an explicit connection check for diagnostics.
- Review the existing `config doctor` work on `develop` (merge `0553203`).
  Evaluate it against current providers before integrating. Add starter
  config, validation and provider discovery where needed. Keep secrets out
  of diagnostics.
- Document local and hosted setup, provider selection, input budgets and
  exit behaviour. Include tested shell examples.

### 0.5–0.8 — Prove the workflows

Prioritise these by actual use. Each can ship independently.

- **Saved work.** Test context round trips and artifact persistence across
  restarts. The [BBS design](Pychat/lmchat/docs/bbs-design.md) remains a
  candidate for explicit cross-session retrieval. Search returns titles
  and IDs. The user chooses what to read and send.
- **Media.** Retest local vision after downscaling. Consider speech-to-text
  as another explicit input source once text pipelines are dependable.
- **Deployment.** Exercise standalone and container workflows. Document
  read-only inputs, writable destinations, session mounts and workspace
  confinement. Verify that a denied write is visible to the host.
- **Interactive convenience.** Consider `/pwd` and `/cd` if real sessions
  call for them. Require a concrete workflow before adding text utilities.

### 0.9–1.0 — Stabilise the public interface

Release 1.0 when the following checks pass on the supported platforms.

- A new user can install, configure, diagnose and run a first prompt from
  the published instructions.
- Shell tests verify exit codes, output streams, quoting, empty input,
  partial streams and write failures with no live credentials.
- Trusted scripts and raw data remain distinct. A model response or input
  file containing operator syntax cannot start a new command.
- Local file operations run without provider access. Provider selection and
  context boundaries are documented and tested.
- Redirects, session restore and workspace confinement survive restart and
  failure tests. Container examples use mounts appropriate to the operation.
- Representative `.ptt` scripts pass a compatibility suite. Changes to the
  CLI, grammar, configuration or saved formats have migration guidance.

BBS and transcription are optional for 1.0. Autonomous execution, a general
shell language, a suite of GNU utility replacements, SSH server mode, GUI
control and a plugin marketplace are outside this release plan.
