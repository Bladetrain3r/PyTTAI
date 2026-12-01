import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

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


if __name__ == "__main__":
    unittest.main()
