import unittest
import io
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import main
from lmchat.core.chat import ChatController
from lmchat.core.controllers import CommandController
from lmchat.core.models import CommandResult, Conversation
from lmchat.core.parser import parse_statement
from lmchat.core.providers import LLMProvider


class FakeProvider:
    name = "fake"

    def __init__(self):
        self.config = {"model": "fake", "max_tokens": 10}
        self.calls = []
        self.last_usage = None
        self.responses = ["answer"]

    count_tokens = LLMProvider.count_tokens

    def stream_completion(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        self.last_usage = {"input": 3, "output": 2}
        yield response


class TokenBudgetTests(unittest.TestCase):
    def setUp(self):
        self.chat = ChatController.__new__(ChatController)
        self.provider = FakeProvider()
        self.chat.providers = SimpleNamespace(
            get_current=lambda: self.provider, current_provider="fake",
            providers={"fake": self.provider})
        self.chat.config = {"token_warn_threshold": 5, "token_log": False}
        self.chat.interactive = False
        self.chat.budget_aborted = False
        self.chat.conversation = Conversation()
        self.chat.session_usage = []
        self.chat.last_token_estimate = None
        self.chat._build_system_prompt = lambda: None

    def test_heuristic_counts_text_but_not_image_data(self):
        self.assertEqual(self.provider.count_tokens([
            {"role": "system", "content": "abcd"},
            {"role": "user", "content": [
                {"type": "text", "text": "abc"},
                {"type": "image_url", "image_url": {"url": "x" * 10000}},
            ]},
        ]), (2, "estimate"))

    def test_noninteractive_warn_and_proceed_and_tokenuse(self):
        self.assertTrue(self.chat.send_message("x" * 24))
        self.assertEqual(len(self.provider.calls), 1)
        usage = self.chat._handle_tokenuse_command("").content
        self.assertIn("6 tokens (estimate, fake)", usage)
        self.assertIn("3 in / 2 out", usage)

    def test_stream_heading_uses_configured_provider_name(self):
        self.chat.providers.current_provider = "grok-code"
        self.chat.providers.providers = {"grok-code": self.provider}
        output, status = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(status):
            self.assertTrue(self.chat.send_message("hello"))
        self.assertIn("grok-code:", status.getvalue())
        self.assertIn("answer", output.getvalue())
        self.assertNotIn("grok-code:", output.getvalue())

    def test_pipeline_streams_response_without_provider_label_on_stdout(self):
        self.chat.providers.current_provider = "grok-code"
        self.chat.providers.providers = {"grok-code": self.provider}
        output, status = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(status):
            result = self.chat._run_ai_segment(
                CommandResult.success_text("question"), None, "")

        self.assertTrue(result.success)
        self.assertIn("grok-code:", status.getvalue())
        self.assertIn("answer", output.getvalue())
        self.assertNotIn("grok-code:", output.getvalue())

    def test_quiet_empty_response_remains_visible_as_an_error(self):
        self.chat.quiet = True
        self.provider.responses = [""]
        output, status = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(status):
            self.assertFalse(self.chat.send_message("hello"))

        self.assertEqual(output.getvalue(), "")
        self.assertIn("Warning: empty response from fake.", status.getvalue())

    def test_noninteractive_abort_removes_turn_and_stops_pipeline(self):
        self.chat.config["token_noninteractive_policy"] = "abort"
        self.assertFalse(self.chat.send_message("x" * 24))
        self.assertEqual(self.chat.conversation.messages, [])
        self.assertTrue(self.chat.budget_aborted)
        result = self.chat._run_ai_segment(CommandResult.success_text("x" * 24), None, "")
        self.assertFalse(result.success)
        self.assertEqual(result.code, "TOKEN_BUDGET")
        self.assertEqual(self.provider.calls, [])

    def test_interactive_cancel_and_proceed(self):
        self.chat.interactive = True
        with patch("builtins.input", return_value="cancel"):
            self.assertFalse(self.chat.send_message("x" * 24))
        self.assertEqual(self.chat.conversation.messages, [])
        with patch("builtins.input", side_effect=["invalid", "proceed"]):
            self.assertTrue(self.chat.send_message("x" * 24))
        self.assertEqual(self.provider.calls[0][0][-1]["content"], "x" * 24)

    def test_truncate_keeps_history_and_image(self):
        self.chat.interactive = True
        self.chat.conversation.add_message("assistant", "abcd")
        content = [
            {"type": "text", "text": "x" * 30},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}},
        ]
        self.chat.conversation.add_message("user", content)
        with patch("builtins.input", return_value="t"):
            self.assertTrue(self.chat._stream_and_record())
        sent = self.provider.calls[0][0]
        self.assertEqual(sent[0]["content"], "abcd")
        self.assertEqual(sent[-1]["content"][0]["text"], "x" * 16)
        self.assertEqual(sent[-1]["content"][1], content[1])
        self.assertEqual(self.chat.conversation.messages[-2].content, sent[-1]["content"])

    def test_truncate_refuses_when_history_alone_exceeds_threshold(self):
        self.chat.interactive = True
        self.chat.conversation.add_message("assistant", "x" * 24)
        with patch("builtins.input", return_value="t"):
            self.assertFalse(self.chat.send_message("new"))
        self.assertEqual(len(self.chat.conversation.messages), 1)
        self.assertFalse(self.provider.calls)

    def test_pipeline_truncates(self):
        self.chat.interactive = True
        with patch("builtins.input", return_value="truncate"):
            result = self.chat._run_ai_segment(CommandResult.success_text("x" * 40), None, "")
        self.assertTrue(result.success)
        self.assertEqual(self.provider.calls[0][0][-1]["content"], "x" * 20)
        self.assertEqual(self.chat.conversation.messages, [])

    def test_pipeline_stops_after_abort(self):
        self.chat.config["token_noninteractive_policy"] = "abort"
        self.chat.commands = CommandController()
        self.chat.commands.register_command(
            "source", lambda args: CommandResult.success_text("x" * 24))
        self.chat._execute_pipeline(parse_statement("/source :ai :ai"))
        self.assertTrue(self.chat.budget_aborted)
        self.assertEqual(self.provider.calls, [])

    def test_large_input_truncation_uses_available_budget(self):
        self.chat.interactive = True
        with patch("builtins.input", return_value="t"):
            self.assertTrue(self.chat.send_message("x" * 2_000_000))
        self.assertEqual(self.provider.calls[0][0][-1]["content"], "x" * 20)

    def test_compaction_disabled_by_default(self):
        self.chat.config.update(token_warn_threshold=1000, context_token_limit=100)
        self.chat.conversation.add_message("user", "x" * 200)
        self.chat.conversation.add_message("assistant", "y" * 100)
        self.assertTrue(self.chat.send_message("hello"))
        self.assertEqual(len(self.provider.calls), 1)
        self.assertEqual(len(self.chat.conversation.messages), 4)

    def test_compaction_summarizes_and_records_usage(self):
        self.chat.config.update(token_warn_threshold=1000, autocompact=True,
                                context_token_limit=100)
        self.provider.responses = ["summary", "answer"]
        self.chat.conversation.add_message("user", "x" * 180)
        self.chat.conversation.add_message("assistant", "y" * 20)
        self.assertTrue(self.chat.send_message("hello"))
        self.assertEqual(len(self.provider.calls), 2)
        summary_request, options = self.provider.calls[0]
        self.assertLessEqual(self.provider.count_tokens(summary_request)[0] +
                             options["max_tokens"], 100)
        sent = self.provider.calls[1][0]
        self.assertEqual(sent[0]["content"], "[Earlier conversation summary]\nsummary")
        self.assertEqual(sent[1]["content"], "hello")
        self.assertEqual(len(self.chat.session_usage), 2)
        self.assertEqual(self.chat.conversation.messages[0].content, sent[0]["content"])

    def test_failed_or_unfit_summary_preserves_history(self):
        self.chat.config.update(token_warn_threshold=1000, autocompact=True,
                                context_token_limit=100)
        self.chat.conversation.add_message("user", "x" * 180)
        self.chat.conversation.add_message("assistant", "y" * 20)
        self.provider.responses = [RuntimeError("failed"), "answer"]
        self.assertTrue(self.chat.send_message("hello"))
        self.assertEqual(self.chat.conversation.messages[0].content, "x" * 180)
        self.assertEqual(len(self.chat.session_usage), 1)

        self.chat.conversation.clear()
        self.chat.conversation.add_message("user", "x" * 500)
        self.provider.calls.clear()
        self.provider.responses = ["answer"]
        self.assertTrue(self.chat.send_message("hello"))
        self.assertEqual(len(self.provider.calls), 1)
        self.assertEqual(self.chat.conversation.messages[0].content, "x" * 500)

    def test_summary_that_does_not_reduce_context_is_discarded(self):
        self.chat.config.update(token_warn_threshold=1000, autocompact=True,
                                context_token_limit=100)
        self.chat.conversation.add_message("user", "x" * 200)
        self.provider.responses = ["large summary " * 30, "answer"]
        self.assertTrue(self.chat.send_message("hello"))
        self.assertEqual(self.chat.conversation.messages[0].content, "x" * 200)
        self.assertEqual(self.provider.calls[1][0][0]["content"], "x" * 200)
        self.assertEqual(len(self.chat.session_usage), 2)

    def test_compaction_boundary_survives_history_limit_and_save(self):
        self.chat.config.update(token_warn_threshold=1000, autocompact=True,
                                context_token_limit=100, max_conversation_length=3)
        self.chat.conversation.add_message("user", "hidden earlier turn")
        self.chat.conversation.add_message("assistant", "hidden response")
        self.chat.conversation.add_message("user", "x" * 180)
        self.chat.conversation.add_message("assistant", "y" * 20)
        self.provider.responses = ["summary", "answer"]
        self.assertTrue(self.chat.send_message("hello"))
        self.assertEqual(self.chat.conversation.messages[0].content, "hidden earlier turn")
        visible = self.chat.conversation.get_messages_for_api(max_messages=3)
        self.assertEqual([msg["content"] for msg in visible],
                         ["[Earlier conversation summary]\nsummary", "hello", "answer"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "session.json"
            self.chat.conversation.save(path)
            restored = Conversation.load(path)
        self.assertEqual(restored.get_messages_for_api(), visible)

    def test_compaction_is_not_kept_if_new_turn_fails(self):
        self.chat.config.update(token_warn_threshold=1000, autocompact=True,
                                context_token_limit=100)
        self.chat.conversation.add_message("user", "x" * 180)
        self.chat.conversation.add_message("assistant", "y" * 20)
        self.provider.responses = ["summary", RuntimeError("context error")]
        self.assertFalse(self.chat.send_message("hello"))
        self.assertEqual([msg.content for msg in self.chat.conversation.messages],
                         ["x" * 180, "y" * 20])
        self.assertEqual(len(self.chat.session_usage), 1)

    def test_summary_that_still_exceeds_context_is_discarded(self):
        self.chat.config.update(token_warn_threshold=1000, autocompact=True,
                                context_token_limit=100)
        self.chat.conversation.add_message("user", "x" * 180)
        self.chat.conversation.add_message("assistant", "y" * 20)
        self.provider.responses = ["z" * 160, "answer"]
        self.assertTrue(self.chat.send_message("n" * 300))
        self.assertEqual(self.chat.conversation.messages[0].content, "x" * 180)
        self.assertEqual(self.provider.calls[1][0][0]["content"], "x" * 180)

    def test_summary_must_leave_room_for_response(self):
        self.chat.config.update(token_warn_threshold=1000, autocompact=True,
                                context_token_limit=100)
        self.chat.conversation.add_message("user", "x" * 180)
        self.chat.conversation.add_message("assistant", "y" * 20)
        self.provider.responses = ["z" * 120, "answer"]
        self.assertTrue(self.chat.send_message("n" * 220))
        self.assertEqual(self.chat.conversation.messages[0].content, "x" * 180)


class CommandLineBudgetTests(unittest.TestCase):
    def test_redirected_input_exits_after_abort(self):
        chat = Mock()
        chat.budget_aborted = False
        chat.providers.get_current.return_value = None

        def abort(_):
            chat.budget_aborted = True
            return True

        chat.process_input.side_effect = abort
        with patch.object(main, "ChatController", return_value=chat), \
             patch.object(main.os, "system"), \
             patch("sys.argv", ["main.py", "-a"]), \
             patch("sys.stdin.isatty", return_value=False), \
             patch("builtins.input", side_effect=["oversized", "later"]):
            with self.assertRaises(SystemExit) as result:
                main.main()
        self.assertEqual(result.exception.code, 1)
        chat.process_input.assert_called_once_with("oversized")


if __name__ == "__main__":
    unittest.main()
