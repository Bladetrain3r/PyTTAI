import io
import logging
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import main
from lmchat.core.chat import ChatController
from lmchat.core.logger import configure_logger, log_result
from lmchat.core.models import CommandResult


def clear_application_logger():
    logger = logging.getLogger("pyttai")
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
        handler.close()
    logger.addHandler(logging.NullHandler())


class DiagnosticLoggerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.addCleanup(clear_application_logger)
        self.app_dir = Path(self.temp_dir.name)

    def test_command_results_have_utc_flat_fields_and_severity(self):
        logger = configure_logger({"level": "DEBUG"}, self.app_dir)
        log_result(CommandResult.error(
            "File not found: x", code="FILE_NOT_FOUND"), logger)
        log_result(CommandResult.nothing("No results"), logger)
        log_result(CommandResult.success_text("done"), logger)
        logger.handlers[0].flush()

        lines = (self.app_dir / "pyttai.log").read_text(encoding="utf-8").splitlines()
        self.assertRegex(
            lines[0],
            r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z ERROR pyttai: "
            r"status=ERROR code=FILE_NOT_FOUND fmt=error msg=\"File not found: x\"$")
        self.assertIn(" INFO pyttai: status=NOTHING code=- fmt=nothing msg=", lines[1])
        self.assertIn(" DEBUG pyttai: status=SUCCESS code=- fmt=text msg=", lines[2])

    def test_result_messages_are_truncated(self):
        logger = configure_logger({"level": "DEBUG"}, self.app_dir)
        log_result(CommandResult.success_text("x" * 500), logger)
        logger.handlers[0].flush()
        line = (self.app_dir / "pyttai.log").read_text(encoding="utf-8")
        self.assertIn('msg="' + ("x" * 239) + '…"', line)

    def test_token_usage_is_logged_as_fields(self):
        logger = configure_logger({"level": "INFO"}, self.app_dir)
        chat = ChatController.__new__(ChatController)
        chat.logger = logger
        chat.config = {"token_log": False}
        chat.session_usage = []
        provider = SimpleNamespace(
            config={"model": "model-x"},
            last_usage={"input": 12, "output": 4})

        chat._record_usage("grok-code", provider)
        logger.handlers[0].flush()
        line = (self.app_dir / "pyttai.log").read_text(encoding="utf-8")
        self.assertIn(
            "event=token_usage provider=grok-code model=model-x "
            "input_tokens=12 output_tokens=4", line)

    def test_syslog_destination_uses_stdlib_handler(self):
        with patch("lmchat.core.logger.logging.handlers.SysLogHandler") as handler:
            configure_logger(
                {"destination": "syslog", "syslog_address": "/tmp/log.sock"},
                self.app_dir)
        handler.assert_called_once_with(address="/tmp/log.sock")


class QuietOutputTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(clear_application_logger)

    def test_quiet_suppresses_status_but_not_result_errors(self):
        chat = ChatController.__new__(ChatController)
        chat.quiet = True
        with tempfile.TemporaryDirectory() as directory:
            chat._logger = configure_logger(
                {"level": "ERROR", "path": str(Path(directory) / "pyttai.log")})

            stdout, stderr = io.StringIO(), io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                chat.status("routine notice")
                chat.render_result(CommandResult.error(
                    "File not found", code="FILE_NOT_FOUND"))

            self.assertEqual(stdout.getvalue(), "")
            self.assertIn("Error: File not found", stderr.getvalue())
            self.assertNotIn("routine notice", stderr.getvalue())
            clear_application_logger()

    def test_quiet_image_error_keeps_actionable_suggestion(self):
        chat = ChatController.__new__(ChatController)
        chat.quiet = True
        provider = SimpleNamespace(supports_vision=lambda: True)
        chat.providers = SimpleNamespace(get_current=lambda: provider)
        chat.file = SimpleNamespace(compress_image=Mock(return_value=CommandResult.error(
            "resize failed", suggestion="Install Pillow.")))

        class OversizedImage:
            def __len__(self):
                return ChatController.IMAGE_HARD_LIMIT + 1

        stderr = io.StringIO()
        with redirect_stderr(stderr):
            self.assertFalse(chat.send_image("describe", OversizedImage(), "png"))

        self.assertIn("Image too large to send", stderr.getvalue())
        self.assertIn("Install Pillow.", stderr.getvalue())

    def test_cli_quiet_flag_suppresses_routine_noninteractive_output(self):
        chat = Mock()
        chat.budget_aborted = False
        chat.providers.get_current.return_value = None
        chat.test_connection.return_value = True
        chat.process_input.return_value = True
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(main, "ChatController", return_value=chat) as controller, \
             patch.object(main.os, "system"), \
             patch("sys.argv", ["main.py", "--ass", "--quiet", "-c", "/help"]), \
             patch("sys.stdin.isatty", return_value=False), \
             redirect_stdout(stdout), redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as result:
                main.main()

        self.assertEqual(result.exception.code, 0)
        controller.assert_called_once_with(
            verbose=False, interactive=False, quiet=True)
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(stderr.getvalue(), "")

    def test_quiet_flag_does_not_suppress_interactive_status(self):
        chat = Mock()
        chat.budget_aborted = False
        chat.providers.get_current.return_value = None
        chat.process_input.return_value = False
        stderr = io.StringIO()
        with patch.object(main, "ChatController", return_value=chat) as controller, \
             patch.object(main.os, "system"), \
             patch("sys.argv", ["main.py", "--ass", "--quiet"]), \
             patch("sys.stdin.isatty", return_value=True), \
             patch("builtins.input", return_value="/exit"), \
             redirect_stderr(stderr):
            main.main()

        controller.assert_called_once_with(
            verbose=False, interactive=True, quiet=False)
        self.assertIn("Skipping Testing", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
