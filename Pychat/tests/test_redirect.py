import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from lmchat.core.chat import ChatController
from lmchat.core.controllers import CommandController, FileController
from lmchat.core.models import CommandResult, Conversation
from lmchat.core.parser import ParseError, parse_statement
from lmchat.core.providers import LLMProvider
from lmchat.features.file_input import create_file_handler


class FakeProvider:
    config = {"model": "fake"}
    last_usage = None
    count_tokens = LLMProvider.count_tokens

    def __init__(self):
        self.calls = []

    def stream_completion(self, messages):
        self.calls.append(messages)
        yield "hello"
        yield " world"


class RedirectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.chat = ChatController.__new__(ChatController)
        self.chat.workspace_root = self.root
        self.chat.commands = CommandController()
        self.chat.commands.register_command(
            "source", lambda args: CommandResult.success_text("source\ntext"))
        self.chat.commands.register_command(
            "data", lambda args: CommandResult.success_data({"value": 1}, render="rendered"))
        self.chat.commands.register_command(
            "empty", lambda args: CommandResult.nothing("nothing"))
        self.chat.commands.register_command(
            "failure", lambda args: CommandResult.error("source failed"))
        self.provider = FakeProvider()
        self.chat.providers = SimpleNamespace(
            get_current=lambda: self.provider, current_provider="fake",
            providers={"fake": self.provider})
        self.chat.config = {"token_log": False}
        self.chat.interactive = False
        self.chat.budget_aborted = False
        self.chat.conversation = Conversation()
        self.chat.session_usage = []
        self.chat.last_token_estimate = None
        self.chat._build_system_prompt = lambda: None

    def run_input(self, command):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            self.assertTrue(self.chat.process_input(command))
        return stdout.getvalue(), stderr.getvalue()

    def test_ai_response_is_displayed_once_and_written_verbatim(self):
        path = self.root / "output file.txt"
        path.write_text("old", encoding="utf-8")
        out, err = self.run_input(f'/source :ai summarize :r "{path}"')
        self.assertEqual(out, "hello world\n")
        self.assertEqual(path.read_text(encoding="utf-8"), "hello world")
        self.assertEqual(self.provider.calls[0][-1]["content"], "summarize\n\nsource\ntext")
        self.assertNotIn("Error:", err)

    def test_source_data_tees_once_and_continues_to_ai(self):
        first, second = self.root / "one", self.root / "two"
        out, _ = self.run_input(f"/data :r {first} :r {second} :ai")
        self.assertEqual(out, "rendered\nhello world\n")
        self.assertEqual(first.read_text(encoding="utf-8"), "rendered")
        self.assertEqual(second.read_text(encoding="utf-8"), "rendered")
        self.assertEqual(self.provider.calls[0][-1]["content"], "rendered")

    def test_source_is_displayed_and_written(self):
        path = self.root / "output"
        out, _ = self.run_input(f"/source :r {path}")
        self.assertEqual(out, "source\ntext\n")
        self.assertEqual(path.read_text(encoding="utf-8"), "source\ntext")

    def test_chat_response_is_written_and_remains_in_conversation(self):
        path = self.root / "output file.txt"
        self.chat.conversation.add_message("assistant", "earlier")
        out, _ = self.run_input(f'Generate HTML :r "{path}"')
        self.assertEqual(out, "hello world\n")
        self.assertEqual(path.read_text(encoding="utf-8"), "hello world")
        self.assertEqual(self.provider.calls[0], [
            {"role": "assistant", "content": "earlier"},
            {"role": "user", "content": "Generate HTML"},
        ])
        self.assertEqual(self.chat.conversation.messages[-1].content, "hello world")

    def test_plain_prompt_redirect_confirms_path_unless_quiet(self):
        path = self.root / "Tutorial.html"
        prompt = "Produce a static HTML page explaining LLMs"
        for quiet in (False, True):
            self.chat.quiet = quiet
            out, err = self.run_input(f"{prompt} :r {path}")
            self.assertEqual(self.provider.calls[-1][-1]["content"], prompt)
            self.assertEqual(path.read_bytes(), b"hello world")
            self.assertEqual(out, "hello world\n")
            self.assertEqual(f"Saved to {path}" in err, not quiet)
            path.unlink()

    def test_inline_code_is_literal_before_real_redirect(self):
        path = self.root / "output"
        prompt = f"Explain (`example :r {self.root}/unwanted`) and `x :ai revise`"
        self.run_input(f"{prompt} :r {path}")
        self.assertEqual(self.provider.calls[0][-1]["content"], prompt)
        self.assertEqual(len(self.provider.calls), 1)
        self.assertEqual(list(self.root.iterdir()), [path])

    def test_chat_response_feeds_following_ai_and_redirect(self):
        path = self.root / "output"
        out, _ = self.run_input(f"Generate HTML :ai revise :r {path}")
        self.assertEqual(out, "hello world\nhello world\n")
        self.assertEqual(self.provider.calls[1][-1]["content"], "revise\n\nhello world")
        self.assertEqual(path.read_text(encoding="utf-8"), "hello world")
        self.assertEqual(len(self.chat.conversation.messages), 2)

    def test_chat_coupled_file_response_feeds_redirect(self):
        source, output = self.root / "source.txt", self.root / "output"
        source.write_text("file content", encoding="utf-8")
        self.chat.file = FileController()
        self.chat.commands.register_command("file", create_file_handler(self.chat))
        out, _ = self.run_input(f"/file {source} summarize :r {output}")
        self.assertEqual(out, "hello world\n")
        self.assertEqual(output.read_text(encoding="utf-8"), "hello world")
        self.assertIn("summarize", self.provider.calls[0][-1]["content"])
        self.assertIn("file content", self.provider.calls[0][-1]["content"])

    def test_chat_coupled_image_response_feeds_redirect(self):
        output = self.root / "output"
        self.chat.file = SimpleNamespace(read_file=Mock(
            return_value=CommandResult.success_data({
                "data": "encoded", "format": "png",
            })))
        self.chat.commands.register_command("file", create_file_handler(self.chat))
        out, _ = self.run_input(f"/file image.png describe :r {output}")
        self.assertEqual(out, "hello world\n")
        self.assertEqual(output.read_text(encoding="utf-8"), "hello world")
        self.assertEqual(self.provider.calls[0][-1]["content"][0]["text"], "describe")

    def test_plain_chat_without_operator_is_unchanged(self):
        for prompt in ('Explain "use :r literally"', "Explain :unknown", 'unclosed "quote'):
            with self.subTest(prompt=prompt):
                self.run_input(prompt)
                self.assertEqual(self.provider.calls[-1][-1]["content"], prompt)

    def test_chat_invalid_redirect_does_not_call_provider(self):
        for prompt in ("Generate HTML :r", "Generate HTML :r one two",
                       "Generate HTML :r@fake file"):
            with self.subTest(prompt=prompt):
                out, err = self.run_input(prompt)
                self.assertEqual(out, "")
                self.assertIn("Parse error", err)
                self.assertEqual(self.provider.calls, [])

    def test_failed_chat_does_not_run_operators(self):
        path = self.root / "output"

        def fail(messages):
            yield "partial"
            raise RuntimeError("provider failed")

        self.provider.stream_completion = fail
        out, err = self.run_input(f"Generate HTML :r {path} :ai")
        self.assertEqual(out, "partial\n")
        self.assertIn("provider failed", err)
        self.assertFalse(path.exists())

    def test_failed_command_chat_does_not_run_operators(self):
        source, output = self.root / "source.txt", self.root / "output"
        source.write_text("file content", encoding="utf-8")
        self.chat.file = FileController()
        self.chat.commands.register_command("file", create_file_handler(self.chat))

        def fail(messages):
            raise RuntimeError("provider failed")
            yield

        self.provider.stream_completion = fail
        out, err = self.run_input(f"/file {source} summarize :r {output}")
        self.assertEqual(out, "")
        self.assertIn("provider failed", err)
        self.assertNotIn("NOT_PIPEABLE", err)
        self.assertFalse(output.exists())

    def test_invalid_syntax_fails_before_executing_source(self):
        for suffix in (":r", ":r one two", ':r ""', ":r@fake file"):
            with self.subTest(suffix=suffix):
                with self.assertRaises(ParseError):
                    parse_statement(f"/source {suffix}")
                out, err = self.run_input(f"/source {suffix}")
                self.assertEqual(out, "")
                self.assertIn("Parse error", err)

    def test_failed_or_empty_source_does_not_write(self):
        path = self.root / "output"
        for command in ("failure", "empty"):
            with self.subTest(command=command):
                self.run_input(f"/{command} :r {path} :ai")
                self.assertFalse(path.exists())
                self.assertEqual(self.provider.calls, [])

    def test_write_failures_and_workspace_escape_stop_chain(self):
        outside = self.root.parent / (self.root.name + "-outside")
        self.addCleanup(outside.unlink, missing_ok=True)
        link = self.root / "link"
        link.symlink_to(outside)
        for path in (self.root / "missing" / "file", self.root, outside, link):
            with self.subTest(path=path):
                out, err = self.run_input(f'/source :r "{path}" :ai')
                self.assertEqual(out, "source\ntext\n")
                self.assertIn("Error:", err)
                self.assertNotIn("Saved to", err)
                self.assertEqual(self.provider.calls, [])
                self.assertFalse(outside.exists())


if __name__ == "__main__":
    unittest.main()
