# PyTTAI handover — 2026-12-21

PyTTAI is a shell supplement with an interactive mode. The host shell
owns automation. Sequai has been dropped from the plan.

## Orientation

- Read `Roadmap.md` for direction and proposed 1.0 release checks.
- Root `CHANGELIST` is the per-version worklog. Preserve its history.
- `README.md` covers current usage. `TECHNICAL_BRIEF.md` maps the code.
- `Pychat/lmchat/docs/slash-colon-spec.md` defines the operator grammar.
  Historical roadmaps and generated `Pychat/blob/` material can be stale.
- The full June 9 handover is preserved at `1029824:HANDOVER.md`.
  The planning migration starts at that revision and changes docs only.

## Current state

- PR #20 merged at `1029824`. The user confirmed plain prompt redirection.
  `:r` writes the response and keeps it available to the next operator.
- From `Pychat/`, run `python3 -m unittest discover -s tests`.
  The baseline has 58 passing tests.
- A malformed redirect and a write to a missing parent both reported
  errors but returned zero from `main.py -a -q -c`.
- `-c -` reads trusted instructions. Raw stdin as data is proposed.
- Review the config doctor work on `develop` (`0553203`) before building
  another implementation. It is separate from this migration.

## After Neon's review
The roadmap, changelist and operator spec now prioritise explicit provider
selection. A synthetic CLI run reproduced local failure followed by a mock
cloud request carrying both file and context markers and exit zero. No
live data or providers were used. The planning changes do not fix runtime
behaviour. Scripts will stop on first error. Branching stays in the shell.
The trusted-script migration from `-c` to `-f` is planned, not implemented.

The 0.3.1 exit-code contract is documented in Roadmap.md. It remains
unimplemented. Status 4 signals provider failure and never promises that
repeating a request is safe.

Design the optional decision capability in 0.3.0 for planned `:decide`
in 0.3.5. TECHNICAL_BRIEF.md records Nimble and Decider 2B tags and
the optional comparison. Inventory verified only. No inference performed.

Research starts at research/README.md. The brief for Neon is in
research/deciders/README.md. The survey is pending.

Next implement 0.3.0 with mock provider call counters for startup probes,
token counts and generation. A failed local selection must leave every
unselected provider untouched. Verify offline file commands separately.
=======
Define multiline failure handling before implementing CLI exit status.
Keep the continue/quit signal independent of command success. Add process
tests that check output streams, artifacts and the exit code together.
See the roadmap for the remaining proposed sequence.

## Dogfooding examples

- See `examples/README.md`, `collect.ptt` and `review-cli.ptt` under examples.
  At 757ea50, verified five test names, both source blocks and a parse
  error with empty stdout and exit zero. One local llama3.2:3b review
  misquoted the loop condition. Recheck step 2 when CLI status changes.
