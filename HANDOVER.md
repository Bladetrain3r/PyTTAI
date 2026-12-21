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

## Next decision

Define multiline failure handling before implementing CLI exit status.
Keep the continue/quit signal independent of command success. Add process
tests that check output streams, artifacts and the exit code together.
See the roadmap for the remaining proposed sequence.

## Dogfooding examples

- See `examples/README.md`, `collect.ptt` and `review-cli.ptt` under examples.
  At 757ea50, verified five test names, both source blocks and a parse
  error with empty stdout and exit zero. One local llama3.2:3b review
  misquoted the loop condition. Recheck step 2 when CLI status changes.
