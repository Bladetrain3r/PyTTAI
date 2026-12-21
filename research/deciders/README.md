# Decider models — research brief for Neon

**Which decision method should PyTTAI try first for small local models,
and when should it decline to return a label?**

Start with a short survey of prior and contemporary work. Trace useful
ideas from conventional classification through modern constrained generation
and native decision interfaces. Include work that challenges the proposed
design. The first deliverable is a literature review. No model runs needed.

## Where this fits

- [Roadmap](../../Roadmap.md) — provider capabilities in 0.3.0 and the
  proposed operator in 0.3.5.
- [Decision contract](../../Pychat/lmchat/docs/slash-colon-spec.md#bounded-decisions)
  — a successful decision returns exactly one caller-supplied label.
- [Local trial](../../TECHNICAL_BRIEF.md#local-decision-trial) — the two
  installed Ollama candidates and the initial comparison protocol.

For example, an input ticket might ask for a refund while mentioning a
crash. What evidence would justify choosing `support`, `bug` or an explicitly
offered `unknown`? An answer outside the list is a separate validation failure.

## Questions to investigate

| Question | What would help us decide? |
|---|---|
| Which methods support arbitrary labels at request time? | Compare fixed classifiers, embedding similarity, candidate scoring, constrained decoding and prompt-only selection. Identify where training or a model-specific template is required. |
| What does a System One or Decider interface actually expose? | Check primary documentation and implementation examples. Distinguish the model, serving protocol and PyTTAI adapter. Verify whether it returns text, an index or scores. |
| What changes the answer without changing the task? | Look for position bias, label length and tokenisation effects, wording sensitivity and instructions embedded in input data. |
| When is abstention useful? | Compare explicit unknown labels with score thresholds. Identify evidence for calibration, coverage and errors among accepted decisions. |
| What transfers to our two local models? | Check model cards and templates for `nimble:latest` and `hf.co/cosetoenor/decider-2b-GGUF:latest`. Flag uncertain provenance or unsupported interfaces. A local tag alone cannot establish either. |

## Suggested handoff

Add `survey.md` here and link it under Findings. Use the
[template](../TEMPLATE.md) as a guide. Include primary links and dates,
a comparison of methods, the strongest counterexample and a ranked
shortlist of experiments. Explain what can be decided from published
evidence and what needs a local trial.

For a first experiment, consider comparing two methods on identical
synthetic tickets, then reversing label order. Keep the expected answers
fixed. Report valid outputs and correct answers over **all** trials,
abstentions, disagreements after reordering and latency. Record invalid
outputs separately from legitimate negative decisions. If a method
requires unavailable backend support, report that limitation directly.

## Findings

Awaiting the initial survey.
