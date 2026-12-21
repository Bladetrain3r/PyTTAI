# The Slash-Colon Command System
### Shell composition through 0.3

## 1. Scope

The host shell handles branching, loops and orchestration. PyTTAI
statements compose a chat or command result with explicit operators.
This document describes the target grammar. See the
[roadmap](../../../Roadmap.md) for rollout and the
[README](../../../README.md) for current CLI limitations.

- A slash command starts a statement. Plain chat, prompted commands and
  `:ai` invoke a model. File contents, raw input and model replies remain
  data throughout a pipeline.
- Script preprocessing applies to trusted scripts only in the target CLI.
  Use `-f FILE` or `-f -` after migration. Today those forms use `-c`.
  The target `-c` consumes one statement even if it starts with `#` or
  matches an existing filename.
- Planned `/stdin` consumes raw UTF-8 text once. Reject a script that
  claims stdin for both commands and data before running any statement.

## 2. Line classification (DECIDED)

Each input line is exactly one of:

| Line starts with | Classified as | Operator parsing |
|---|---|---|
| `/`              | **Statement** | Yes |
| `#` (scripts only) | Comment - ignored | No |
| anything else    | **Chat message** | Registered operators |

Chat messages can feed registered operators such as `:r` and `:ai`. The
prompt before the first operator is sent as a normal conversation turn;
its streamed response feeds the chain. Unknown colon words before the
first operator remain literal chat text, as do operators inside double quotes
or paired single backticks in the chat prompt.
Without an operator, chat messages are sent verbatim.

Blank lines are ignored in scripts and no-ops interactively.

### Line continuation

A statement ending in a single backslash (`\`) continues on the next
line in trusted scripts. The backslash and newline are
replaced with a single space. Interactive continuation is not implemented.
Continuation applies to statements only - chat messages are single
lines (multiline chat input is a UI concern, not a grammar concern).

## 3. Statement structure (DECIDED)

```
(/command [input] [params...] | chat prompt) [:op [opargs]]...
```

- A statement is a **pipeline** of segments separated by operator
  tokens.
- The first segment is a chat prompt or a slash command: `command -> input ->
  params` in that order (e.g. `/file roadmap.txt` = command `file`,
  input `roadmap.txt`).
- Each subsequent segment begins with an operator token and consumes
  the **CommandResult of the preceding segment** as its input.
- Operator tokens are recognized only as whitespace-delimited words
  beginning with `:` that match the operator registry. Unknown `:words`
  in slash statements or after the first operator are a parse error
  (fail loudly, before execution).

### Quoting

Double quotes make text literal: operators, backslashes and `#` inside
`"..."` are not interpreted. `\"` escapes a quote inside quotes. This
is the escape hatch for prompts that legitimately contain `:tokens`:

```ptt
/file notes.txt :ai "Explain what :r means in this file"
```

### Execution and short-circuit

| Running result | Remaining operators | Target CLI behaviour |
|---|---|---|
| SUCCESS | Consume the preceding value | Exit zero on success |
| NOTHING | Skip the rest of this chain | Continue the script, exit zero if no errors |
| ERROR | Stop the chain and report on stderr | Stop the script immediately, exit nonzero |

A search with no matches yields NOTHING. A failed search yields ERROR.
An interactive error returns to the prompt. Keep session termination separate
from command success. A partial stream can already be visible on stdout
when an error occurs. It must never feed a redirect.

## 4. Operator registry

| Operator | Meaning | Status |
|---|---|---|
| `:ai [prompt]` | Stateless request using the current provider | Implemented |
| `:ai@name [prompt]` | Explicit provider for this segment only | Implemented |
| `:r path` | Overwrite with UTF-8 text, display once and pass through | Implemented, atomic replacement planned |
| `:rr path` | Append UTF-8 text and pass through | Planned for 0.3.3 |
| `:decide[@name] [labels] [instruction]` | Choose one supplied label | Planned for 0.3.5 |

Today only `:ai` accepts a provider selector. The planned `:decide`
uses the same selection rules. A redirect takes one nonempty
path. Double-quote paths containing spaces. The display newline is separate
from the result. Specify append separators and failure semantics before
implementing `:rr`.

The proposed `:s`, `:ss` and `:i` operators were dropped. Use the host
shell for branching and begin a fresh statement with `/file` to read a
different input. These names are outside the registry. The usual rules
for unknown colon words still apply.

### Bounded decisions

**Target for 0.3.5.** The input is the preceding value. Use the current
provider or select a configured alias for one segment. Apply the same
routing, budget and context rules as stateless `:ai`. Never interpret the
chosen label as a command.

```ptt
/file ticket.txt :decide [bug,feature,support,unknown]
/file proposal.md :decide@local [approve,review,reject] Assess readiness :r verdict.txt
```

The proposed syntax requires a bracketed list of two or more
distinct, case-sensitive identifiers matching `[A-Za-z0-9_-]+`, separated
by commas with optional surrounding spaces. Reject empty entries and
duplicates before execution. Parse these as labels separately from
`/file` Python list literals. The trailing instruction is optional.

| Outcome | Exit | Decision output |
|---|---|---|
| Exact candidate, including a negative choice or an explicitly offered abstention | 0 | One label |
| Upstream NOTHING | 0 | No call, no label and no redirect |
| Invalid list or unsupported provider capability or vocabulary | 2 | No decision request |
| Budget or required-context stop | 3 | No decision generated |
| Unavailable service, incomplete reply, empty or invalid choice | 4 | No label or downstream action |
| A subsequent write fails | 5 | The validated label may already be visible |

Validate the complete response before displaying or forwarding anything
from this segment. A text adapter may remove a single final line ending.
Reject explanations, multiple answers and wrong case. Never guess a
nearest label, invent an abstention, retry or fall back automatically.
Return the exact label as TEXT. Display it once with a newline. Confidence
metadata, if supplied, stays off stdout.

For shell capture use a single decision after a bare data source, as above.
Earlier streaming segments in a longer chain can already have written to
stdout. A quiet flag suppresses status messages only.

### Command invocation forms (DECIDED)

The three forms of `/file` illustrate the distinction between local
output, chat and stateless requests. Other commands can support a subset.

| Form | Example | Behavior |
|---|---|---|
| **Bare** | `/file notes.md` | Output only. Result rendered to the client (cat-equivalent for text; DATA/MIME metadata for non-text). No AI. |
| **Chat-coupled** (trailing prompt) | `/file notes.md anything missing?` | Command output + prompt join the **ongoing conversation with full history** as a chat turn. The content is **not echoed to the client** (you have it already) - it lives in conversation context; only the model's reply renders. |
| **Pipeline** (`:ai`) | `/file notes.md :ai summarise` | Stateless plumbing: the segment result goes to the model **without** conversation history, and the response does not join it. |

The discriminator is purely syntactic: bare path(s) only = output;
trailing text = chat-coupled; `:ai` = pipeline. The chat-coupled form is
**permanent**, not a deprecation candidate - it is how a model can ask
for a file mid-conversation and receive it in context:

```
aimodel: Can you pass the files through so I can confirm XYZ?
/file ["foo.bar", "/home/bar.food"] Take a look
aimodel: I've taken a look and XYZ does apply.
```

### Command variants - `@` (DECIDED)

`@` is the language's "which target/flavor" selector. It appears in two
places, same meaning both times:

- On operators: `:ai@claude` - this operator, via the named provider.
- On commands: `/persist@context` - this command, in the named variant.

A command variant takes no inline argument of its own (it's a mode
switch); regular args still follow. `/persist <file>` saves a file;
`/persist@context [name]` saves the conversation. Unknown variants on a
command are a clean error from that command's handler.

The retrieval side of saved contexts: `/sessions` lists them,
`/restore <name>` loads one. Context names are basenamed - they can't
escape the sessions directory.

### Multi-file input (DECIDED)

The current `/file` command accepts either a single bare path or a
Python-style list:

```ptt
/file notes.md
/file ["a.md", '/home/b.py'] compare
```

- Lists are parsed with `ast.literal_eval` (Pythonic: both quote styles
  work). Input not starting with `[` is a single bare path - first
  whitespace ends it; paths with spaces use the list form.
- The tokenizer treats a bracketed list as one token **before** operator
  splitting - a `:` inside a quoted filename is never an operator.
- Each file becomes an ordered block in one message; text files get
  `--- <name> ---` headers (same headers in bare/cat output, so pipeline
  mode inherits the format).
- **Failure semantics: strict by default** - any unreadable path fails
  the whole command with an error naming it. Config flag
  `file_skip_missing: true` switches to skip-and-warn (warning to
  stderr, readable files still sent).

## 5. Values and providers

- TEXT passes verbatim. DATA uses the plain rendering when available
  (for example, one filename per line), otherwise pretty-printed JSON.
  `::` and `:json` remain reserved in operator positions.
- `:ai` neither reads nor writes conversation history. Configured system
  context still applies. A chat turn can feed a stateless segment.
- The 0.3.0 target resolves the selected provider on demand before any
  remote operation, including token counting. An unavailable provider
  fails the statement. A named segment leaves the session selection
  unchanged. Current startup may still probe and select other providers.

## 6. Non-goals

The grammar excludes shell variables, loops, conditional execution and
general glob expansion. Individual commands can accept patterns or lists.

## 7. Grammar sketch (informative)

```
script      := line*
line        := comment | blank | statement | chat
comment     := "#" .*                          ; scripts only
statement   := "/" word segment-args (operator segment-args)*
chat        := <chat prompt> (operator segment-args)*
operator    := (":ai" | ":decide") [ "@" word ] | ":r" | ":rr"
               ; :decide requires a label list, :decide and :rr planned
segment-args:= (word | quoted)*
quoted      := '"' (escaped | <not '"'>)* '"'
```

The tokenizer also recognises bracketed file lists. The registry table
distinguishes available operators from planned ones.
