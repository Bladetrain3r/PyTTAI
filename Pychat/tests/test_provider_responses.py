import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from lmchat.core import providers


class OpenAIResponsesProviderTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.openai_patch = patch.object(
            providers,
            "openai",
            SimpleNamespace(OpenAI=Mock(return_value=self.client)),
            create=True,
        )
        self.openai_patch.start()
        self.has_openai_patch = patch.object(providers, "HAS_OPENAI", True)
        self.has_openai_patch.start()
        self.addCleanup(self.openai_patch.stop)
        self.addCleanup(self.has_openai_patch.stop)
        self.provider = providers.OpenAIProvider({"api_key": "unit-test"})

    def test_streams_responses_api_text_and_usage(self):
        self.client.responses.create.return_value = iter([
            SimpleNamespace(type="response.output_text.delta", delta="Hello"),
            SimpleNamespace(type="response.refusal.delta", delta="No."),
            SimpleNamespace(
                type="response.completed",
                response=SimpleNamespace(
                    usage=SimpleNamespace(input_tokens=4, output_tokens=2)
                ),
            ),
        ])

        chunks = list(self.provider.stream_completion(
            [{"role": "user", "content": "Hi"}],
            temperature=0.4,
            reasoning="high",
            max_tokens=123,
        ))

        self.assertEqual(chunks, ["Hello", "No."])
        self.assertEqual(self.provider.last_usage, {"input": 4, "output": 2})
        request = self.client.responses.create.call_args.kwargs
        self.assertEqual(request["input"], [{"role": "user", "content": "Hi"}])
        self.assertEqual(request["max_output_tokens"], 123)
        self.assertEqual(request["reasoning"], {"effort": "high"})
        self.assertTrue(request["stream"])
        self.assertFalse(request["store"])
        self.assertNotIn("temperature", request)

    def test_converts_multimodal_content_for_responses(self):
        messages = [{
            "role": "user",
            "content": [
                {"type": "text", "text": "Describe this"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}},
            ],
        }]

        self.assertEqual(
            self.provider._convert_input(messages),
            [{
                "role": "user",
                "content": [
                    {"type": "input_text", "text": "Describe this"},
                    {
                        "type": "input_image",
                        "image_url": "data:image/png;base64,abc",
                    },
                ],
            }],
        )

    def test_openai_compatible_provider_keeps_chat_completions(self):
        self.client.chat.completions.create.return_value = iter([
            SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(content="Local"))],
                usage=None,
            ),
        ])
        compatible = providers.OpenAICompatibleProvider({})

        self.assertEqual(
            list(compatible.stream_completion([{"role": "user", "content": "Hi"}])),
            ["Local"],
        )
        self.client.chat.completions.create.assert_called_once()
        self.client.responses.create.assert_not_called()

    def test_failed_response_event_raises(self):
        self.client.responses.create.return_value = iter([
            SimpleNamespace(
                type="response.failed",
                response=SimpleNamespace(
                    error=SimpleNamespace(message="Request failed")
                ),
            ),
        ])

        with self.assertRaisesRegex(RuntimeError, "Request failed"):
            list(self.provider.stream_completion(
                [{"role": "user", "content": "Hi"}]
            ))


class AnthropicProviderTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.stream = MagicMock()
        self.stream.__enter__.return_value = self.stream
        self.stream.text_stream = iter(["Claude"])
        self.stream.get_final_message.return_value = SimpleNamespace(
            usage=SimpleNamespace(input_tokens=3, output_tokens=2)
        )
        self.client.messages.stream.return_value = self.stream
        self.anthropic_patch = patch.object(
            providers,
            "anthropic",
            SimpleNamespace(Anthropic=Mock(return_value=self.client)),
            create=True,
        )
        self.anthropic_patch.start()
        self.has_anthropic_patch = patch.object(providers, "HAS_ANTHROPIC", True)
        self.has_anthropic_patch.start()
        self.addCleanup(self.anthropic_patch.stop)
        self.addCleanup(self.has_anthropic_patch.stop)
        self.provider = providers.ClaudeProvider({
            "api_key": "unit-test",
            "model": "claude-sonnet-5-5",
            "temperature": 0.4,
        })

    def test_stream_omits_unsupported_temperature(self):
        self.assertEqual(
            list(self.provider.stream_completion(
                [{"role": "user", "content": "Hello"}],
                reasoning="high",
                temperature=0.4,
            )),
            ["Claude"],
        )
        request = self.client.messages.stream.call_args.kwargs
        self.assertNotIn("temperature", request)
        self.assertEqual(request["thinking"], {"type": "adaptive"})
        self.assertEqual(self.provider.last_usage, {"input": 3, "output": 2})

    def test_count_tokens_uses_converted_messages_and_system(self):
        self.client.messages.count_tokens.return_value = SimpleNamespace(input_tokens=42)
        messages = [
            {"role": "system", "content": "System"},
            {"role": "user", "content": [
                {"type": "text", "text": "Hi"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}},
            ]},
        ]
        self.assertEqual(self.provider.count_tokens(messages), (42, "provider"))
        request = self.client.messages.count_tokens.call_args.kwargs
        self.assertEqual(request["system"], "System")
        self.assertEqual(request["messages"][0]["content"][1]["source"]["data"], "abc")

    def test_count_failure_falls_back_to_heuristic(self):
        self.client.messages.count_tokens.side_effect = RuntimeError("unavailable")
        self.assertEqual(self.provider.count_tokens([
            {"role": "user", "content": "abcde"}
        ]), (2, "estimate"))


class GeminiProviderTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.models.generate_content_stream.return_value = iter([
            SimpleNamespace(
                text="Gemini",
                usage_metadata=SimpleNamespace(
                    prompt_token_count=3,
                    candidates_token_count=4,
                    total_token_count=9,
                ),
            ),
        ])
        self.genai_patch = patch.object(
            providers,
            "genai",
            SimpleNamespace(Client=Mock(return_value=self.client)),
            create=True,
        )
        self.genai_patch.start()
        self.has_genai_patch = patch.object(providers, "HAS_GENAI", True)
        self.has_genai_patch.start()
        self.genai_types_patch = patch.object(
            providers,
            "genai_types",
            SimpleNamespace(
                Part=SimpleNamespace(from_text=lambda **kwargs: kwargs),
                Content=lambda **kwargs: kwargs,
                GenerateContentConfig=lambda **kwargs: SimpleNamespace(**kwargs),
                ThinkingConfig=lambda **kwargs: kwargs,
            ),
            create=True,
        )
        self.genai_types_patch.start()
        self.addCleanup(self.genai_patch.stop)
        self.addCleanup(self.has_genai_patch.stop)
        self.addCleanup(self.genai_types_patch.stop)
        self.provider = providers.GeminiProvider({"api_key": "unit-test"})

    def test_usage_counts_candidate_tokens_not_thinking_tokens(self):
        self.assertEqual(
            list(self.provider.stream_completion(
                [{"role": "user", "content": "Hello"}]
            )),
            ["Gemini"],
        )
        self.assertEqual(self.provider.last_usage, {"input": 3, "output": 4})

    def test_count_tokens_includes_system_as_content(self):
        self.client.models.count_tokens.return_value = SimpleNamespace(total_tokens=23)
        messages = [
            {"role": "system", "content": "System"},
            {"role": "assistant", "content": "Earlier"},
            {"role": "user", "content": "Hi"},
        ]
        self.assertEqual(self.provider.count_tokens(messages), (23, "provider"))
        request = self.client.models.count_tokens.call_args.kwargs
        self.assertEqual(request["model"], self.provider.model)
        self.assertEqual(request["contents"][0]["parts"], [{"text": "System"}])
        self.assertEqual(request["contents"][1]["role"], "model")
        self.assertNotIn("config", request)

    def test_count_failure_falls_back_to_heuristic(self):
        self.client.models.count_tokens.side_effect = RuntimeError("unavailable")
        self.assertEqual(self.provider.count_tokens([
            {"role": "user", "content": "abcde"}
        ]), (2, "estimate"))


if __name__ == "__main__":
    unittest.main()
