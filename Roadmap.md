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

**Every invocation must have a predictable destination, predictable side
effects and an observable outcome.** This is the central acceptance test
for the plan revised after Neon's independent review.

The target 1.0 workflow below uses proposed syntax unavailable today.

```sh
git diff | pyttai --provider local --no-context -q -c '/stdin :ai Review these changes :r review.md'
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
- Keep instructions separate from data. Give single statements, trusted
  scripts and raw input distinct entry points. Leave branching to the host
  shell. Drop `:s`, `:ss` and `:i` from the plan. Start a fresh `/file`
  statement when a workflow needs a different input.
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

The current CLI can exit zero after a failed write, run piped text as
commands or treat a statement as a script because a matching file exists.
Startup probes configured providers. If the selected local provider fails,
another provider can receive the prompt and preloaded context. A synthetic
CLI test reproduced this with a mock cloud provider even under `-q`.
See [current limits](README.md#non-interactive-use) before scripting.

## Delivery plan following review

These are targets. Each milestone includes regression tests using fake
providers and temporary configs, without real credentials or model calls.

### 0.3.0 — Choose the destination before sending data

- Resolve the invocation's `--config` or the usual user config. Select
  the provider in this order of precedence, from highest to lowest.
  Use `--provider`, configured `active_provider`, then the default endpoint. An unknown or unavailable selection
  must fail. A missing explicit config must also fail. Never choose a
  provider because it connected first.
- Load clients on demand. Local commands must work with all endpoints down
  and make zero network requests. Apply the same resolution to chat,
  `/provider switch`, prompted commands, images and `:ai@name`. A named
  segment is an explicit choice for that segment alone. Before release,
  decide whether `--provider` pins the entire invocation or only sets its
  initial provider. Test conflicts with both explicit forms.
- Check routing before probes, remote token counts, compaction or generation.
  With local down and mock cloud available, assert nonzero status, a useful
  error even under `-q`, and zero calls of any kind to cloud. Check both
  file and context markers. Also test a successful explicit switch.

- Design the provider capability interface for 0.3.5. A provider can
  generate text, choose a label, or support both. Resolve capabilities
  from configuration without probing every endpoint.

### 0.3.1 — Separate scripts, statements and process outcomes

| Intent | Current CLI | Planned CLI |
|---|---|---|
| Interactive | No arguments | No arguments with a terminal |
| One statement | `-c '...'` may read a file or drop a leading `#` | `-c '...'` always means one statement |
| Trusted script | `-c job.ptt` | `-f job.ptt` or `--script job.ptt` |
| Trusted command stream | `-c -` | `-f -` |
| Raw text | Save to a file first | `-c '/stdin ...'` from 0.3.2 |

- Reject implicit non-terminal input before provider setup. A missing
  `-f` file must fail locally. Only script mode processes comments and
  continuations. Test a literal `# heading` and a statement matching a
  filename. Never infer script mode from the filesystem.
- This breaks existing script invocations. Publish the mapping and warn
  existing users before cutover. Update examples and wrappers together.
  Migrate scripts before upgrading so a former filename cannot become
  an unintended prompt.
- Separate continue/quit from execution status. SUCCESS and NOTHING exit
  zero. NOTHING skips the remaining operators in its chain. ERROR exits
  nonzero and stops a script immediately. Interactive errors return to the
  prompt. Test that a failed provider switch prevents a subsequent send
  and a failed write prevents a subsequent persist.

#### Exit-code contract

Target for non-interactive runs from 0.3.1. **The current CLI does not
implement this table.** The first error stops the script and determines
the process status. Branch on the number. Diagnostic wording can change.

| Exit | Outcome | Examples |
|---|---|---|
| 0 | Success or NOTHING | Completed work, empty search, clean `/exit` |
| 1 | Unexpected internal failure | Unclassified exception or unmapped error |
| 2 | Usage, configuration, input or confinement | Bad flag, parse error, unknown provider, invalid candidate list, missing input, invalid UTF-8, workspace escape |
| 3 | Local policy stop | Token budget abort, missing required context |
| 4 | Provider or transport failure | Connection refused, HTTP 429 or 503, timeout, empty response, interrupted stream, out-of-set or malformed decision |
| 5 | Output or persistence failure | Redirect, append or session write failed |

Status 0 does not guarantee a new file. NOTHING skips redirects. Status 4
identifies where failure occurred. A request may already have incurred a
charge or streamed partial output. Only the caller can decide whether to
retry or send the same data to another approved provider. A write failure
after successful generation returns 5 so the caller can fix storage first.

Example for the planned CLI once raw stdin lands in 0.3.2. Run in a fresh
output directory with a captured, nonempty `changes.diff`. This Bash script
allows one fallback only when the caller approves the backup and accepts
possible duplicate charges. It discards streamed stdout, uses the saved
review and preserves the final attempt’s status.

```bash
review() {
    pyttai --provider "$1" -q -c '/stdin :ai Review :r review.md' < changes.diff > /dev/null
}
rc=0
review local || rc=$?
if [[ $rc == 4 && ${ALLOW_BACKUP:-no} == yes ]]; then
    rc=0
    review ollama-backup || rc=$?
fi
exit "$rc"
```

### 0.3.2 — Read text as data

- Read `/stdin` once. Preserve whitespace and line breaks. Empty input
  yields NOTHING. Reject invalid UTF-8 and NUL-containing text before
  any model call. Keep explicit image handling separate. Remove the silent
  Latin-1 fallback for text files and explain how to convert legacy files.
- Never parse the payload as instructions. Test diffs containing `/exit`,
  `#`, backslashes and `:r out`. Reject conflicting stdin consumers,
  including a trusted stdin script that uses `/stdin`, before its first
  statement executes.
- Use consistent quoted paths in `/file`, `/find`, `/persist` and redirects.
  Cover spaces, Windows backslashes, list literals and shell escaping.

### 0.3.3 — Make output failures observable

- Keep stdout streaming. A caller can receive a prefix before failure.
  Return a nonzero status, report the error on stderr and discard partial
  scripted turns. Decide separately how to display interrupted chat turns.
- For `:r`, stage a complete UTF-8 result beside the destination and
  replace it atomically. Preserve the old bytes on failure and clean up
  temporary files. Test permissions, symlinks, workspace boundaries and
  read-only mounts before committing to replacement semantics.
- Add `:rr` for append. Specify exact newline handling and partial append
  recovery before shipping. Overwrite guarantees do not extend to append
  or shell redirection. Test two writes with and without final newlines.

### 0.3.4 — Protect diagnostics and context

- Log metadata only. Use synthetic markers to check stdout diagnostics,
  stderr, file logs and syslog under verbose and quiet modes. Exclude
  payloads, credentials and raw config values from diagnostics. Redact
  secrets in config display and assignment acknowledgements.
- Add `--no-context` to suppress preload files. Distinguish required files
  (abort before sending if missing) from optional files (warn even in
  quiet mode). Document system prompt and history behaviour separately.
- Run the CLI against a local streaming fixture. Interrupt the stream,
  inject a write failure and verify exit code, both streams, history,
  previous destination bytes and absence of later script side effects.

### 0.3.5 — Bounded decisions

Give the shell a single validated label it can branch on. The caller
chooses the allowed outcomes and owns every action that follows.
This proposed statement uses a configured provider alias.

```ptt
/file ticket.txt :decide@local [bug,feature,support,unknown] Classify the ticket
```

- Add `:decide` and `:decide@name` using the
  [decision contract](Pychat/lmchat/docs/slash-colon-spec.md#bounded-decisions).
  Support native System One decision endpoints, fixed-label classifiers
  and generators with validated output through the same provider interface.
- Buffer the decision until validated. Test valid negative labels, explicit
  abstention, unsupported choices, extra prose, interrupted replies and
  redirects. A rejected answer must never reach stdout or a later operator.
- Use the [decider research brief](research/deciders/README.md) to compare
  methods and identify model-specific constraints before choosing adapters.
- Use mock providers for regression tests. Run the optional
  [local comparison](TECHNICAL_BRIEF.md#local-decision-trial) separately
  with Nimble and Decider 2B. Report label validity and classification
  accuracy independently before recommending a backend.

### 0.4 — Installation, diagnosis and deployment

- Package a `pyttai` executable and verify a clean install. Document local
  and hosted setup, input budgets, quoting and migration from legacy CLI use.
- Review `config doctor` on `develop` (merge `0553203`). Its key checks
  depend on registry attributes missing from Claude and Gemini. Test both
  providers with missing and supplied credentials. Keep network checks explicit.
- Forward container arguments and process status. Align the session mount
  with runtime storage. Verify read-only inputs, writable outputs and
  denied writes from the host.

### 0.5–0.8 — Prove the workflows

Prioritise these by actual use. Each can ship independently.

- **Saved work.** Test context round trips and artifact persistence across
  restarts. The [BBS design](Pychat/lmchat/docs/bbs-design.md) remains a
  candidate for explicit cross-session retrieval. Search returns titles
  and IDs. The user chooses what to read and send.
- **Media.** Retest local vision after downscaling. Consider speech-to-text
  as another explicit input source once text pipelines are dependable.
- **Machine-readable output.** Explore structured execution metadata and
  separate validation for model-generated data if shell workflows need it.
  Neither implies executing generated instructions.
- **Interactive convenience.** Consider `/pwd` and `/cd` if real sessions
  call for them. Require a concrete workflow before adding text utilities.

### 0.9–1.0 — Stabilise the public interface

Proposed coverage includes Bash on Linux and macOS and PowerShell on
Windows. Record passing platforms and any gaps before claiming support.

- Run the published install, configuration, diagnosis and first-request
  instructions from a clean environment on each supported platform.
- Exercise all invocation modes in subprocess tests. Assert exact exit
  codes, stdout, stderr and artifact bytes for success, NOTHING, parse
  errors, partial streams, denied writes and a failing multiline script.
- Confirm zero provider calls for local operations and zero calls to
  unselected providers when the selected endpoint is down. Verify raw
  input and model replies cannot trigger commands or extra writes.
- Verify a standalone decision emits exactly one requested label on
  success with content. Invalid replies exit 4 without emitting a label,
  writing a file or silently switching providers.
- Prove diagnostic redaction with synthetic secrets and verify context
  omission and missing-file policy before remote token counting.
- Verify restart, session restore, workspace confinement and preservation
  of existing files on interrupted overwrite, including container runs.
- Run representative migrated `.ptt` scripts. Publish compatibility notes
  for CLI, grammar, configuration and saved formats.

BBS and transcription are optional for 1.0. Autonomous execution, a general
shell language, a suite of GNU utility replacements, SSH server mode, GUI
control and a plugin marketplace are outside this release plan.
