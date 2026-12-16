# Provider Maintenance Runbook

Monthly review of the official provider SDKs and vendor model catalogues.
Intended to be run by a Copilot agent automation. The output is a short
report, plus code changes only where a vendor change requires them.

Scope: `Pychat/lmchat/core/providers.py` (provider classes),
`Pychat/requirements.txt` (SDK floor pins), and
`Pychat/lmchat/config/config_example.json` (example model names).

## Schedule

The Copilot Automations `interval` trigger supports `hourly`, `daily` and
`weekly` only. Configure a weekly run (Monday, 00:00 UTC). Exactly one Monday
falls in days 1-7 of every month, so the run does the review once per month:
exit without action if the run's UTC day of month is greater than 7.

## 1. SDK check

For each package in `Pychat/requirements.txt` (`anthropic`, `openai`,
`google-genai`), compare the floor pin with the latest release on PyPI
(for example https://pypi.org/project/openai/) and its changelog. Look for
changes to:

- the request parameter names used in `providers.py`: `max_tokens`,
  `max_completion_tokens`, `max_output_tokens`, `temperature`,
  `reasoning_effort`, `reasoning`, `thinking`, `thinking_config`,
  `stream_options`
- streaming and usage objects (`include_usage`, `usage`, `text_stream`,
  `get_final_message`)
- `models.list` response shape (`id`, `name`, `display_name`)

Raise a floor pin only when the code needs a newer SDK for a parameter it
already sends. Do not add new dependencies.

## 2. Model catalogue check

For each vendor provider, compare the `DEFAULT_MODEL` class constant in
`providers.py` with the vendor's current model list and deprecation notices:

- `OpenAIProvider` (`openai`)
- `ClaudeProvider` (`anthropic`)
- `GeminiProvider` (`gemini`)
- `XAIProvider` (`xai`)

Record new model families and any model announced as deprecated or retired.
Compare against vendor documentation and deprecation pages; do not depend
on a local API key.

## 3. Parameter impact matrix

Check each parameter-sensitive code path against the vendor changes:

| Code path | Location | Check |
|---|---|---|
| `OpenAIProvider.NO_SAMPLING_PREFIXES` and `_supports_sampling` | `providers.py:205-213` | New reasoning-model families that reject `temperature`, or families that now accept it |
| `OpenAIProvider.stream_completion` (`max_output_tokens`, `reasoning`) | `providers.py:244-260` | Responses API parameter names and the `reasoning` object shape |
| `OpenAICompatibleProvider.MAX_TOKENS_PARAM` | `providers.py:103-104` | Models that require a different token-limit name. Override this on a subclass, not in the base class |
| `OpenAICompatibleProvider.stream_completion` (`temperature`, `reasoning_effort`, `stream_options`) | `providers.py:147-166` | Accepted values, and whether a server rejects `stream_options` (see `track_usage`) |
| `ClaudeProvider.stream_completion` (`thinking`) | `providers.py:377-393` | Models that support `{"type": "adaptive"}` thinking, and any change to the thinking type |
| `GeminiProvider.stream_completion` (`temperature`, `thinking_config`) | `providers.py:480-496` | Whether `thinking_budget` values `0` and `-1` are still valid, and models where thinking cannot be disabled |

Rules:

- A parameter is **added** for a model when the vendor requires it, and
  **removed** when the vendor no longer accepts it.
- Change only the branch that matches the affected model family. Do not
  change behaviour for models that are still in the catalogue.

## 4. Retired models

Apply this section only when the vendor has fully retired a model (it is
no longer available and no longer listed), not when it is only deprecated.

1. If the default model (`DEFAULT_MODEL`) is retired, switch it to the
   vendor's recommended replacement. Call the change out in the report,
   because it changes default behaviour.
2. Remove a model-specific branch only when no active model still matches
   it. For example, drop a `NO_SAMPLING_PREFIXES` entry only when no
   current model starts with that prefix.
3. Archive the removed code on the `providers/legacy` branch so it can be
   restored. Create the branch from `main` if it does not exist. Commit the
   removed code with a message that names the provider, the retired model,
   and the retirement date.
4. Partial retirements (a family that still has active models) are reported
   only. Do not archive them.

## 5. Verify

Run the existing unit tests in `Pychat/tests`. They use `unittest`. Do not add
new test infrastructure for a maintenance change.

## 6. Report

Post a PR, or a status note if nothing changed, with:

- the SDK versions checked and any pin changes
- models added, deprecated or retired, per provider
- parameter changes, with the `providers.py` lines touched
- the `providers/legacy` commit for any archived code
- the test result

If nothing has changed, write one line: "No provider changes this month."
