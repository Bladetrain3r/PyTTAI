# PyTTAI research

Use this directory to investigate questions that could change how PyTTAI
works. The [roadmap](../Roadmap.md) records the product plan. A promising
finding here is a proposal until the project adopts it.

| Topic | Question | Status |
|---|---|---|
| [Decider models](deciders/README.md) | How can a small local model reliably choose one label from a caller's list? | Brief ready for Neon |

## Contributing a finding

1. Start with a decision PyTTAI needs to make. Add a topic directory and
   link it here, or contribute to an existing topic.
2. Copy the [study template](TEMPLATE.md) into the topic directory under a
   descriptive name. A short note covering several related sources is fine.
3. Link the note from the topic index. Distinguish published results,
   local observations and hypotheses. Record conflicting or negative results.
4. Recommend one change or experiment, including what would rule it out.
   If adopted, link the relevant spec, issue or commit back to the note.

Use synthetic examples or redistributable datasets. Keep private prompts,
credentials, model weights and large raw logs out of the repository.

## Other questions worth exploring

- **Shell integration.** How can callers distinguish a valid negative
  decision from an abstention, empty input or failed request?
- **Provider privacy.** How can a local test prove which endpoints saw
  content during token counting, compaction and generation?
- **Small-model workflows.** When does splitting a task into two decisions
  improve accuracy enough to justify the extra latency and failure modes?
