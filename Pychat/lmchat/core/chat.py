#!/usr/bin/env python3
"""
Core ChatController - Orchestrates all components
"""

import csv
import json
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

from .models import Conversation, Config, CommandResult, Message, OutputFormat
from .parser import parse_statement, parse_chat_statement, ParseError, RedirectSegment
from .controllers import (
    ClipboardController, 
    FileController,
    SessionController,
    CommandController,
    safe_resolve
)
from .providers import ProviderManager
from .logger import configure_logger, get_logger, log_event, log_result

class ChatController:
    """Main controller that orchestrates all chat functionality"""
    
    def __init__(self, config_path: Optional[Path] = None, verbose: bool = False,
                 interactive: Optional[bool] = None, quiet: bool = False):
        # Force UTF-8
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stdin.reconfigure(encoding='utf-8')
        
        # Store verbose flag
        self.verbose = verbose
        self.interactive = sys.stdin.isatty() if interactive is None else interactive
        self.quiet = quiet and not self.interactive
        self.budget_aborted = False
        
        # Setup paths
        self.app_dir = Path.home() / ".pyttai"
        self.app_dir.mkdir(exist_ok=True)
        
        # Initialize configuration
        config_path = config_path or (self.app_dir / "config.json")
        self.config = Config(config_path)

        # Workspace root for traversal mitigation. Opt-in standalone (None =
        # no confinement, current behavior); auto-/workspace in a container.
        # The app enforces the boundary - it doesn't rely on container mounts.
        self.workspace_root = self._resolve_workspace_root()

        # Set defaults if new config
        if not self.config.data:
            self.config.data = Config.get_default_config()
            self.config.save()

        logging_config = self.config.get("logging", {})
        self.logger = configure_logger(logging_config, self.app_dir)
        if self.verbose:
            self.logger.setLevel(logging.DEBUG)
        
        # Initialize provider manager
        self.providers = ProviderManager()
        self._setup_providers()
        
        # Initialize controllers
        self.clipboard = ClipboardController()
        self.file = FileController()
        self.session = SessionController(self.app_dir / "sessions")
        self.commands = CommandController()
        
        # Initialize conversation
        self.conversation = Conversation()

        # Per-session token usage rows; persisted to tokens.csv unless
        # config "token_log" is false
        self.session_usage = []
        self.last_token_estimate = None

        # Context preload (config "context_file"): mtime cache + once-per-path
        # warnings so a missing/edited file is handled without per-turn spam
        self._context_cache = {}
        self._context_warned = set()

        # Register built-in commands
        self._register_builtin_commands()

    @property
    def logger(self):
        return getattr(self, "_logger", get_logger())

    @logger.setter
    def logger(self, value):
        self._logger = value

    def status(self, message, *args, **kwargs):
        """Print routine status output unless quiet noninteractive mode is active."""
        if not getattr(self, "quiet", False):
            kwargs.setdefault("file", sys.stderr)
            print(message, *args, **kwargs)

    def log_result(self, result: CommandResult):
        """Record a command result on the diagnostic channel."""
        log_result(result, getattr(self, "logger", get_logger()))

    def error(self, message: str, code: Optional[str] = None,
              suggestion: Optional[str] = None):
        """Report an error to stderr and the diagnostic log."""
        self.log_result(CommandResult.error(message, code=code, suggestion=suggestion))
        print(message, file=sys.stderr)
        if suggestion:
            print(suggestion, file=sys.stderr)
    
    def _setup_providers(self):
        """Setup LLM providers from config"""
        # Setup default LMStudio provider for backward compatibility
        default_provider = {
            "type": "lmstudio",
            "base_url": self.config.get("base_url", "http://localhost:1234"),
            "model": self.config.get("model", "local-model"),
            "timeout": self.config.get("timeout", 60.0),
            "max_tokens": self.config.get("max_tokens", 4096),
            "temperature": self.config.get("temperature", 0.7)
        }
        # Optional keys pass through only when set
        for key in ("reasoning", "track_usage"):
            if self.config.get(key) is not None:
                default_provider[key] = self.config.get(key)
        
        # Add default provider
        result = self.providers.add_provider("default", default_provider)
        if not result.success:
            self.error(f"Could not setup default provider: {result.error}",
                       code=result.code)
        
        # Load additional providers from config
        providers_config = self.config.get("providers", {})
        loaded_providers = []
        failed_providers = []
        
        for name, pconfig in providers_config.items():
            result = self.providers.add_provider(name, pconfig)
            if result.success:
                loaded_providers.append(name)
            else:
                failed_providers.append((name, result))
        
        # Show provider loading feedback based on verbose flag
        if self.verbose:
            for name in loaded_providers:
                self.status(f"Loaded provider: {name}")
            for name, result in failed_providers:
                self.error(f"Failed to load provider {name}: {result.error}",
                           code=result.code)
        else:
            # Quiet mode: only show summary if there are multiple providers or failures
            if len(loaded_providers) > 1 or failed_providers:
                if loaded_providers:
                    self.status(f"Loaded providers: {', '.join(loaded_providers)}")
                for name, result in failed_providers:
                    self.error(f"Failed to load {name}: {result.error}",
                               code=result.code)

        for name in loaded_providers:
            log_event(self.logger, logging.DEBUG, "provider_loaded", provider=name)
        
        # Set active provider if specified in config
        active_provider = self.config.get("active_provider")
        if active_provider and active_provider in self.providers.providers:
            self.providers.set_current(active_provider)
    
    def _register_builtin_commands(self):
        """Register core commands.

        Handlers return a CommandResult (rendered by render_result), None for
        pure side effects, or False as the session-exit signal. Never return
        a raw bool from send_message/send_image - False would exit.
        """
        # Help command
        self.commands.register_command(
            "help",
            lambda args: CommandResult.success_text(self.commands.get_help()),
            "Show available commands",
            aliases=["h", "?"]
        )
        
        # Provider commands
        self.commands.register_command(
            "provider",
            self._handle_provider_command,
            "Manage LLM providers",
            aliases=["p"]
        )
        
        # Model info command (for compatibility)
        self.commands.register_command(
            "model",
            self._handle_model_command,
            "Show model information",
            aliases=["m"]
        )
        
        # Clear command (as slash command too)
        self.commands.register_command(
            "clear",
            lambda args: self._clear_conversation(),
            "Clear conversation history",
            aliases=["c"]
        )
        
        # Config command
        self.commands.register_command(
            "config",
            self._handle_config_command,
            "Show or set configuration"
        )
        
        # Token usage command
        self.commands.register_command(
            "tokenuse",
            self._handle_tokenuse_command,
            "Show session token usage",
            aliases=["tokens"]
        )

        # Saved-context commands (the retrieval half of /persist@context)
        self.commands.register_command(
            "sessions",
            self._handle_sessions_command,
            "List saved conversation contexts"
        )
        self.commands.register_command(
            "restore",
            self._handle_restore_command,
            "Restore a saved conversation: /restore <name>"
        )

        # Exit commands - returning False from a handler ends the session
        self.commands.register_command(
            "exit",
            lambda args: False,
            "Exit the application",
            aliases=["quit", "bye"]
        )
    
    def _handle_provider_command(self, args: str) -> CommandResult:
        """Handle provider management commands"""
        if not args:
            providers = self.providers.list_providers()
            lines = ["Configured providers:"]
            lines.extend(f"  {name}: {info}" for name, info in providers.items())
            return CommandResult.success_text("\n".join(lines))

        parts = args.split(maxsplit=1)
        subcommand = parts[0]

        if subcommand == "switch" and len(parts) > 1:
            return self.providers.set_current(parts[1])
        if subcommand == "add":
            return CommandResult.error(
                "Adding providers at runtime is not supported yet",
                code="NOT_IMPLEMENTED",
                suggestion="Use /config providers.NAME.key=value to add providers"
            )
        return CommandResult.error(
            f"Unknown provider subcommand: {subcommand}",
            code="USAGE",
            suggestion="Usage: /provider [switch NAME]"
        )

    def _handle_model_command(self, args: str) -> CommandResult:
        """Handle model command"""
        provider = self.providers.get_current()
        if not provider:
            return CommandResult.error(
                "No provider configured",
                code="NO_PROVIDER",
                suggestion="Check your config and /provider list"
            )

        models = provider.get_models()
        provider_name = self.providers.current_provider
        if not models:
            return CommandResult.error(
                f"Could not fetch model information from {provider_name}",
                code="MODELS_UNAVAILABLE",
                suggestion="Check the provider connection and API key"
            )
        lines = [f"Available models ({provider_name}):"]
        lines.extend(f"  - {model['id']}" for model in models)
        return CommandResult.success_text("\n".join(lines))

    def _handle_config_command(self, args: str) -> CommandResult:
        """Handle config command"""
        if not args:
            lines = ["Current configuration:"]
            for key, value in self.config.data.items():
                if key == "providers" and isinstance(value, dict):
                    lines.append("  providers:")
                    for pname, pconfig in value.items():
                        lines.append(f"    {pname}: {pconfig.get('type', 'unknown')}")
                else:
                    lines.append(f"  {key}: {value}")
            return CommandResult.success_text("\n".join(lines))

        if '=' not in args:
            return CommandResult.error(
                "Missing value",
                code="USAGE",
                suggestion="Usage: /config key=value"
            )

        key, value = args.split('=', 1)
        key = key.strip()
        value = value.strip()

        # Try to parse value as appropriate type
        if value.lower() in ('true', 'false'):
            value = value.lower() == 'true'
        elif value.isdigit():
            value = int(value)
        elif '.' in value and value.replace('.', '', 1).isdigit():
            value = float(value)

        # Handle nested keys (e.g., providers.claude.api_key)
        if isinstance(key, str) and '.' in key:
            keys = key.split('.')
            current = self.config.data
            for k in keys[:-1]:
                if k not in current:
                    current[k] = {}
                current = current[k]
            current[keys[-1]] = value
            self.config.save()
        else:
            self.config.set(key, value)

        return CommandResult.success_text(f"Set {key} = {value}")

    def _clear_conversation(self) -> CommandResult:
        """Clear conversation history"""
        self.conversation.clear()
        return CommandResult.success_text("Conversation cleared.")

    def persist_context(self, name: Optional[str] = None) -> CommandResult:
        """Save the current conversation for later retrieval.

        The /persist@context variant. Distinct from /persist <file>, which
        copies a workspace artifact; this saves the conversation itself.
        """
        if not self.conversation.messages:
            return CommandResult.nothing("No conversation to save")
        # Basename so a name can't escape the sessions dir
        safe = Path(name).name if name else datetime.now().strftime("context_%Y%m%d_%H%M%S")
        if not safe:
            return CommandResult.error("Invalid context name", code="USAGE")
        path = self.session.get_session_path(safe)
        self.conversation.metadata["session_name"] = safe
        try:
            self.conversation.save(path)
        except OSError as e:
            return CommandResult.error(
                f"Could not save context: {e}", code="PERSIST_ERROR")
        return CommandResult.success_text(
            f"Saved {len(self.conversation.messages)} messages to {path}")

    def _handle_sessions_command(self, args: str) -> CommandResult:
        """List saved conversation contexts"""
        names = sorted(self.session.list_sessions())
        if not names:
            return CommandResult.nothing("No saved contexts")
        return CommandResult.success_data(
            {"sessions": names}, render="\n".join(names))

    def _handle_restore_command(self, args: str) -> CommandResult:
        """Restore a saved conversation: /restore <name>"""
        name = args.strip()
        if not name:
            return CommandResult.error(
                "No context name given", code="USAGE",
                suggestion="Usage: /restore <name>  (see /sessions)")
        safe = Path(name).name
        path = self.session.get_session_path(safe)
        if not path.exists():
            return CommandResult.error(
                f"No saved context: {safe}", code="NOT_FOUND",
                suggestion="List saved contexts with /sessions")
        try:
            self.conversation = Conversation.load(path)
        except Exception as e:
            return CommandResult.error(
                f"Could not restore context: {e}", code="RESTORE_ERROR")
        return CommandResult.success_text(
            f"Restored {len(self.conversation.messages)} messages from {safe}")

    def _resolve_workspace_root(self) -> Optional[Path]:
        """Determine the file-operation boundary.

        Explicit config wins; else in a container default to /workspace;
        else None (no confinement). Returns an absolute resolved path or None.
        """
        import os
        configured = self.config.get("workspace_root")
        if configured:
            return Path(configured).expanduser().resolve()
        in_container = os.environ.get("PYTTAI_CONTAINER") or os.path.exists("/.dockerenv")
        if in_container and Path("/workspace").is_dir():
            return Path("/workspace").resolve()
        return None

    def _read_context_file(self, path: str) -> Optional[str]:
        """Read a context_file, cached by mtime so live edits are picked up
        without re-reading unchanged files. Missing/unreadable files warn
        once (to stderr) and are skipped, not fatal."""
        p = Path(path).expanduser()
        try:
            mtime = p.stat().st_mtime
        except OSError:
            if path not in self._context_warned:
                log_event(self.logger, logging.WARNING, "context_file_unavailable",
                          path=path, reason="not_found")
                self.status(f"Warning: context_file not found: {path}")
                self._context_warned.add(path)
            return None
        cached = self._context_cache.get(path)
        if cached and cached[0] == mtime:
            return cached[1]
        try:
            content = p.read_text(encoding="utf-8")
        except OSError as e:
            if path not in self._context_warned:
                log_event(self.logger, logging.WARNING, "context_file_unavailable",
                          path=path, error=e)
                self.status(f"Warning: cannot read context_file {path}: {e}")
                self._context_warned.add(path)
            return None
        self._context_cache[path] = (mtime, content)
        self._context_warned.discard(path)  # readable again - allow future warnings
        return content

    def _build_system_prompt(self) -> Optional[str]:
        """Effective system prompt: system_prompt + context_file contents.

        - both set  -> context appended to the base prompt
        - only one  -> that one
        - neither   -> None
        Context files are read fresh (mtime-cached) each turn, so this is the
        provider's identity and is applied on every turn, including stateless
        :ai segments (statelessness drops history, not identity).
        """
        base = self.config.get("system_prompt") or ""
        cfiles = self.config.get("context_file") or []
        if isinstance(cfiles, str):
            cfiles = [cfiles]
        parts = [c for c in (self._read_context_file(p) for p in cfiles) if c]
        context = "\n\n".join(parts)
        if base and context:
            return f"{base}\n\n{context}"
        return base or context or None

    def _handle_tokenuse_command(self, args: str) -> CommandResult:
        """Show per-provider token usage for this session"""
        estimate = self.last_token_estimate
        estimate_line = (f"Last pre-send input: {estimate['tokens']} tokens "
                         f"({estimate['source']}, {estimate['provider']})"
                         if estimate else None)
        if not self.session_usage:
            return CommandResult.success_text(
                "No token usage recorded this session." +
                (f"\n{estimate_line}" if estimate_line else ""))

        totals = {}
        for row in self.session_usage:
            t = totals.setdefault(row["provider"], [0, 0, 0])
            t[0] += row["tokens_in"]
            t[1] += row["tokens_out"]
            t[2] += 1

        lines = ["Session token usage:"]
        grand_in = grand_out = 0
        for name, (tin, tout, turns) in totals.items():
            lines.append(f"  {name}: {tin} in / {tout} out ({turns} turns)")
            grand_in += tin
            grand_out += tout
        lines.append(f"  total: {grand_in} in / {grand_out} out")
        if estimate_line:
            lines.append(estimate_line)
        if self.config.get("token_log", True):
            lines.append(f"Log: {self.app_dir / 'tokens.csv'}")
        return CommandResult.success_text("\n".join(lines))

    def _record_usage(self, provider_name: str, provider):
        """Record token usage for the turn that just streamed"""
        usage = getattr(provider, "last_usage", None)
        if not usage:
            return
        row = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "provider": provider_name,
            "model": provider.config.get("model", getattr(provider, "model", "")),
            "tokens_in": usage.get("input", 0),
            "tokens_out": usage.get("output", 0),
        }
        self.session_usage.append(row)
        provider.last_usage = None
        log_event(
            self.logger, logging.INFO, "token_usage",
            provider=provider_name, model=row["model"],
            input_tokens=row["tokens_in"], output_tokens=row["tokens_out"])

        if not self.config.get("token_log", True):
            return
        log_path = self.app_dir / "tokens.csv"
        try:
            is_new = not log_path.exists()
            with open(log_path, "a", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                if is_new:
                    writer.writerow(
                        ["timestamp", "provider", "model", "tokens_in", "tokens_out"])
                writer.writerow([row["timestamp"], row["provider"], row["model"],
                                 row["tokens_in"], row["tokens_out"]])
        except OSError as e:
            log_event(self.logger, logging.WARNING, "token_log_write_failed",
                      error=e)
            self.status(f"Warning: could not write token log: {e}")

    def render_result(self, result: CommandResult):
        """Render a CommandResult: content to stdout, errors/notes to stderr.

        NOTHING results keep stdout empty (so pipes stay clean) and print
        any informational message to stderr.
        """
        self.log_result(result)
        if result.is_nothing:
            if result.content:
                self.status(result.content)
        elif result.success:
            if result.format == OutputFormat.DATA:
                if result.render is not None:
                    print(result.render)
                else:
                    print(json.dumps(result.content, indent=2, default=str))
            elif result.content:
                print(result.content)
        else:
            print(f"Error: {result.error}", file=sys.stderr)
            if result.suggestion:
                print(result.suggestion, file=sys.stderr)
    
    def test_connection(self) -> bool:
        """Test current provider connection"""
        provider = self.providers.get_current()
        return provider.test_connection() if provider else False
    
    # Most providers cap images around 10MB of base64; downscale before that
    IMAGE_COMPRESS_THRESHOLD = 5_000_000
    IMAGE_HARD_LIMIT = 10_000_000

    def _count_input(self, provider, name, messages):
        tokens, source = provider.count_tokens(messages)
        self.last_token_estimate = {"tokens": tokens, "source": source, "provider": name}
        return tokens

    @staticmethod
    def _truncate_content(content, length):
        if isinstance(content, str):
            return content[:length]
        result = []
        for part in content:
            part = part.copy()
            if part.get("type") == "text":
                text = part["text"]
                part["text"] = text[:length]
                length = max(0, length - len(text))
            result.append(part)
        return result

    def _guard_input(self, provider, name, messages):
        tokens = self._count_input(provider, name, messages)
        threshold = self.config.get("token_warn_threshold", 8000)
        if not isinstance(threshold, int) or isinstance(threshold, bool) or threshold <= 0:
            return messages
        if tokens <= threshold:
            return messages
        warning = (f"Warning: input is {tokens} tokens "
                   f"({self.last_token_estimate['source']}); threshold is {threshold}.")
        log_event(self.logger, logging.WARNING, "token_budget_warning",
                  tokens=tokens, threshold=threshold, provider=name)
        self.status(warning)
        if not self.interactive:
            if self.config.get("token_noninteractive_policy", "warn-and-proceed") == "abort":
                self.budget_aborted = True
                self.error("Input aborted by token budget policy.",
                           code="TOKEN_BUDGET")
                return None
            return messages

        while True:
            try:
                choice = input("Proceed, truncate latest input, or cancel? [p/t/c] ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                choice = "c"
            if choice in ("p", "proceed"):
                return messages
            if choice in ("c", "cancel"):
                return None
            if choice in ("t", "truncate"):
                break

        content = messages[-1]["content"]
        length = len(content) if isinstance(content, str) else sum(
            len(part.get("text", "")) for part in content if part.get("type") == "text")
        candidate = [dict(message) for message in messages]
        candidate[-1]["content"] = self._truncate_content(content, 0)
        if self._count_input(provider, name, candidate) > threshold:
            self.status("Cannot truncate enough: system, history, or images already exceed "
                        "the threshold.")
            log_event(self.logger, logging.WARNING, "token_budget_truncate_failed",
                      provider=name, reason="minimum_input_exceeds_threshold")
            return None
        low, high = 0, length
        while low < high:
            mid = (low + high + 1) // 2
            candidate[-1]["content"] = self._truncate_content(content, mid)
            if self._count_input(provider, name, candidate) <= threshold:
                low = mid
            else:
                high = mid - 1
        candidate[-1]["content"] = self._truncate_content(content, low)
        if self._count_input(provider, name, candidate) > threshold:
            self.status("Token count changed during truncation; input cancelled.")
            log_event(self.logger, logging.WARNING, "token_budget_truncate_failed",
                      provider=name, reason="count_changed")
            return None
        self.status(f"Truncated latest input to {low} characters.")
        log_event(self.logger, logging.INFO, "token_budget_truncated",
                  provider=name, characters=low)
        return candidate

    def _compact_history(self, provider, name, messages):
        if not self.config.get("autocompact", False):
            return messages
        limit = provider.config.get("context_token_limit",
                                    self.config.get("context_token_limit"))
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 4:
            self.status("Warning: autocompact requires a valid context_token_limit.")
            log_event(self.logger, logging.WARNING, "autocompact_skipped",
                      reason="invalid_context_token_limit")
            return messages
        reserve = min(max((limit + 3) // 4, 4000), limit // 2)
        original_count = self.last_token_estimate["tokens"]
        if original_count < limit - reserve:
            return messages

        max_messages = self.config.get("max_conversation_length", 100)
        visible = self.conversation.get_messages_for_api(max_messages=max_messages)
        start = len(self.conversation.messages) - len(visible)
        history = visible[:-1]
        if not history:
            self.status("Warning: no conversation history available to compact.")
            log_event(self.logger, logging.WARNING, "autocompact_skipped",
                      reason="no_history")
            return messages
        system = [message for message in messages if message["role"] == "system"]
        summary_request = system + history + [{
            "role": "user",
            "content": "Summarize the preceding conversation concisely, preserving "
                       "important facts, decisions, and unresolved tasks.",
        }]
        count = self._count_input(provider, name, summary_request)
        output_limit = min(reserve, limit - count)
        if output_limit <= 0:
            self.status("Warning: conversation is too large to summarize within the context limit.")
            log_event(self.logger, logging.WARNING, "autocompact_skipped",
                      reason="summary_exceeds_context_limit")
            self._count_input(provider, name, messages)
            return messages
        try:
            summary = "".join(provider.stream_completion(
                summary_request, max_tokens=output_limit)).strip()
            self._record_usage(name, provider)
            if not summary:
                raise ValueError("empty summary")
        except Exception as e:
            log_event(self.logger, logging.WARNING, "autocompact_failed", error=e)
            self.status(f"Warning: could not compact conversation: {e}")
            self._count_input(provider, name, messages)
            return messages
        compacted = system + [
            {"role": "user", "content": "[Earlier conversation summary]\n" + summary},
            messages[-1],
        ]
        compacted_count = self._count_input(provider, name, compacted)
        output_tokens = provider.config.get("max_tokens", 4096)
        if not isinstance(output_tokens, int) or isinstance(output_tokens, bool):
            output_tokens = 4096
        if (compacted_count >= original_count or
                compacted_count + max(output_tokens, 1) > limit):
            self.status("Warning: summary did not reduce context enough; keeping history.")
            log_event(self.logger, logging.INFO, "autocompact_discarded",
                      reason="summary_did_not_reduce_context")
            self._count_input(provider, name, messages)
            return messages
        self.conversation.messages[start:-1] = [
            Message("user", "[Earlier conversation summary]\n" + summary,
                    is_summary=True)]
        self.status("Conversation history compacted.")
        log_event(self.logger, logging.INFO, "conversation_compacted",
                  provider=name, previous_tokens=original_count,
                  current_tokens=compacted_count)
        return compacted

    def _stream_and_record(self) -> bool:
        """Stream a response for the current conversation and record it.

        On failure with no output, the just-added user message is removed so
        a bad turn (e.g. rejected payload) isn't re-sent on every later turn.
        """
        provider = self.providers.get_current()

        messages = []
        system_prompt = self._build_system_prompt()
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.extend(self.conversation.get_messages_for_api(
            max_messages=self.config.get("max_conversation_length", 100)
        ))

        name = self.providers.current_provider
        messages = self._guard_input(provider, name, messages)
        if messages is None:
            self.conversation.messages.pop()
            return False
        self.conversation.messages[-1].content = messages[-1]["content"]
        previous_messages = self.conversation.messages[:]
        messages = self._compact_history(provider, name, messages)

        self.status(f"\n{name}: ", end="", flush=True)
        assistant_response = ""

        try:
            for chunk in provider.stream_completion(messages):
                print(chunk, end="", flush=True)
                assistant_response += chunk
            if assistant_response:
                print()  # New line
            self._record_usage(self.providers.current_provider, provider)

            if assistant_response:
                self.conversation.add_message("assistant", assistant_response)
                if hasattr(self, "_pipeline_chat_result"):
                    self._pipeline_chat_result = CommandResult.success_text(
                        assistant_response)
                return True

            self.error(
                f"Warning: empty response from {name}. "
                "The model may have failed to load or hit its context limit.",
                code="EMPTY_RESPONSE")
            if self.conversation.messages != previous_messages:
                self.status("(conversation compaction reverted)")
            self.conversation.messages = previous_messages
            self.conversation.messages.pop()
            return False

        except Exception as e:
            if assistant_response:
                print()
            self.error(f"\n[{name} error] {e}", code="PROVIDER_ERROR")
            if assistant_response:
                # Keep the partial exchange; the turn did produce content
                self.conversation.add_message("assistant", assistant_response)
            else:
                # Drop the failed user turn so the error doesn't repeat forever
                if self.conversation.messages != previous_messages:
                    self.status("(conversation compaction reverted)")
                self.conversation.messages = previous_messages
                self.conversation.messages.pop()
                self.status("(message removed from history - rephrase or fix and retry)")
            return False

    def send_message(self, message: str) -> bool:
        """Send a message and handle the response"""
        if hasattr(self, "_pipeline_chat_result"):
            self._pipeline_chat_result = False
        provider = self.providers.get_current()
        if not provider:
            self.error("No LLM provider configured", code="NO_PROVIDER")
            return False

        self.conversation.add_message("user", message)
        return self._stream_and_record()

    def send_image(self, text: str, image_data: str, image_format: str) -> bool:
        """Send a message with an image to the vision model"""
        if hasattr(self, "_pipeline_chat_result"):
            self._pipeline_chat_result = False
        provider = self.providers.get_current()
        if not provider:
            self.error("No LLM provider configured", code="NO_PROVIDER")
            return False

        # Check if current provider supports vision
        if hasattr(provider, 'supports_vision') and not provider.supports_vision():
            self.error("Current model doesn't support images. Switch to a vision model.",
                       code="UNSUPPORTED_IMAGE_INPUT")
            return False

        # Downscale oversized images instead of letting the provider reject them
        if len(image_data) > self.IMAGE_COMPRESS_THRESHOLD:
            result = self.file.compress_image(image_data)
            if result.success:
                info = result.content
                self.status(f"(image downscaled to {info['width']}x{info['height']} "
                            "to fit provider size limits)")
                log_event(self.logger, logging.INFO, "image_downscaled",
                          width=info["width"], height=info["height"])
                image_data = info["data"]
                image_format = info["format"]
            elif len(image_data) > self.IMAGE_HARD_LIMIT:
                self.error(
                    f"Image too large to send ({len(image_data) // 1024} KB as base64, "
                    f"limit ~{self.IMAGE_HARD_LIMIT // 1024} KB): {result.error}",
                    code="IMAGE_TOO_LARGE", suggestion=result.suggestion)
                return False

        message_content = [
            {
                "type": "text",
                "text": text
            },
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/{image_format};base64,{image_data}"
                }
            }
        ]

        self.conversation.add_message("user", message_content)
        return self._stream_and_record()

    @staticmethod
    def _pipe_text(result: CommandResult) -> str:
        """Render a CommandResult for the next pipe segment.

        Per spec: TEXT passes verbatim; DATA falls back to pretty JSON
        until plain-text renderings exist; :json is reserved for forcing
        structure later.
        """
        if result.format == OutputFormat.DATA:
            if result.render is not None:
                return result.render
            return json.dumps(result.content, indent=2, default=str)
        return result.content if isinstance(result.content, str) else str(result.content)

    def _get_pipeline_provider(self, name: Optional[str]):
        """Resolve the provider for an :ai segment.

        :ai@name connects lazily per spec - configured providers that
        weren't reachable at startup get constructed on first use, with
        no connection test; failure surfaces at call time.
        """
        if name is None:
            provider = self.providers.get_current()
            if not provider:
                raise RuntimeError("No LLM provider configured")
            return provider, self.providers.current_provider

        if name in self.providers.providers:
            return self.providers.providers[name], name

        pconfig = self.config.get("providers", {}).get(name)
        if not pconfig:
            raise RuntimeError(f"Unknown provider: {name}")
        provider_type = pconfig.get("type", name)
        cls = self.providers.PROVIDERS.get(provider_type)
        if not cls:
            raise RuntimeError(f"Unknown provider type: {provider_type}")
        provider = cls(pconfig)  # lazy: no test_connection
        self.providers.providers[name] = provider
        return provider, name

    def _run_ai_segment(self, prev: CommandResult, provider_name: Optional[str],
                        prompt: str) -> CommandResult:
        """Execute one :ai segment: stateless, no conversation history"""
        try:
            provider, name = self._get_pipeline_provider(provider_name)
        except Exception as e:
            return CommandResult.error(
                str(e), code="PROVIDER_ERROR",
                suggestion="Check the provider name against your config")

        piped = self._pipe_text(prev)
        content = f"{prompt}\n\n{piped}" if prompt else piped
        # Stateless: no conversation history, but identity (system prompt +
        # context preload) still applies - per the preload design decision
        messages = []
        system_prompt = self._build_system_prompt()
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": content})

        messages = self._guard_input(provider, name, messages)
        if messages is None:
            return CommandResult.error("Input cancelled by token budget guard",
                                       code="TOKEN_BUDGET")

        self.status(f"\n{name}: ", end="", flush=True)
        response = ""
        try:
            for chunk in provider.stream_completion(messages):
                print(chunk, end="", flush=True)
                response += chunk
            if response:
                print()
            self._record_usage(name, provider)
        except Exception as e:
            if response:
                print()
            return CommandResult.error(
                f"[{name}] {e}", code="PROVIDER_ERROR",
                suggestion="Provider failed mid-pipeline; statement aborted")

        if not response:
            return CommandResult.error(
                f"Empty response from {name}", code="EMPTY_RESPONSE")
        return CommandResult.success_text(response)

    def _execute_pipeline(self, statement) -> bool:
        """Run a parsed statement with an operator chain"""
        command, args = self.commands.parse_input(statement.command_raw)
        self._pipeline_chat_result = None
        try:
            handled, result = self.commands.execute_command(command, args)
            chat_result = self._pipeline_chat_result
        finally:
            del self._pipeline_chat_result
        if not handled:
            self.error(f"Unknown command: /{command} (use /help)",
                       code="UNKNOWN_COMMAND")
            return True
        if result is False:
            return False
        displayed = False
        if result is None and chat_result is False:
            return True
        if result is None and isinstance(chat_result, CommandResult):
            result = chat_result
            displayed = True
        if not isinstance(result, CommandResult):
            self.render_result(CommandResult.error(
                f"/{command} produced no pipeable output",
                code="NOT_PIPEABLE",
                suggestion="Only result-returning command forms can feed operators"))
            return True
        if not result.success:
            # Strict short-circuit; :s/:ss arrive in 0.3.0
            self.render_result(result)
            return True
        if not result.is_nothing:
            self.log_result(result)

        return self._execute_operators(result, statement.chain, displayed)

    def _execute_operators(self, result, chain, displayed=False) -> bool:
        """Apply operators to an initial result, optionally already streamed."""
        # Run the data-operator chain. Stop early on error or on a
        # nothing-to-action result - don't pipe emptiness into a model.
        for segment in chain:
            if not result.success or result.is_nothing:
                break
            if isinstance(segment, RedirectSegment):
                if not displayed:
                    self.render_result(result)
                    displayed = True
                try:
                    path, err = safe_resolve(segment.path, self.workspace_root)
                except ValueError as e:
                    path, err = None, f"Bad path: {e}"
                if err:
                    result = CommandResult.error(err, code="PATH_ESCAPE")
                else:
                    try:
                        path.write_text(self._pipe_text(result), encoding="utf-8")
                    except (OSError, ValueError) as e:
                        result = CommandResult.error(
                            f"Could not write file: {e}", code="FILE_WRITE_ERROR")
                    else:
                        self.status(f"Saved to {path}")
            else:
                result = self._run_ai_segment(result, segment.provider, segment.prompt)
                displayed = result.success and not result.is_nothing
            if result.success and not result.is_nothing:
                self.log_result(result)

        # Successful values have already been displayed by :ai or :r.
        if not result.success or result.is_nothing:
            self.render_result(result)
        return True

    def process_input(self, user_input: str) -> bool:
        """Process user input and return True if should continue"""
        if not user_input.strip():
            return True

        # Check for built-in text commands
        if user_input.lower() == 'clear':
            self.render_result(self._clear_conversation())
            return True

        try:
            statement = (parse_statement(user_input) if user_input.startswith('/')
                         else parse_chat_statement(user_input))
        except ParseError as e:
            self.render_result(CommandResult.error(
                f"Parse error: {e}", code="PARSE_ERROR",
                suggestion='Quote prompt text containing ":" words, '
                           'e.g. :ai "explain what :this does"'))
            return True
        if statement.chain:
            if user_input.startswith('/'):
                return self._execute_pipeline(statement)
            if self.send_message(statement.command_raw):
                result = CommandResult.success_text(
                    self.conversation.messages[-1].content)
                return self._execute_operators(result, statement.chain, displayed=True)
            return True

        # Plain slash command (no operators)
        command, args = self.commands.parse_input(user_input)
        if command:
            handled, result = self.commands.execute_command(command, args)
            if not handled:
                self.error(f"Unknown command: /{command} (use /help)",
                           code="UNKNOWN_COMMAND")
                return True
            # A handler returning False (e.g. /exit) ends the session
            if result is False:
                return False
            if isinstance(result, CommandResult):
                self.render_result(result)
            return True

        # Regular message
        self.send_message(user_input)
        return True
    
    def register_feature(self, feature_module):
        """Register commands from a feature module"""
        if hasattr(feature_module, 'register_commands'):
            feature_module.register_commands(self)
    
    def run(self):
        """Main interaction loop - can be overridden by view"""
        print("Pyttai - AI Shell")
        provider = self.providers.get_current()
        if provider:
            print(f"Provider: {self.providers.current_provider}")
        print("Type /help for commands, 'exit' to quit\n")
        
        while True:
            try:
                user_input = input("\nYou: ")
                if not self.process_input(user_input):
                    break
            except KeyboardInterrupt:
                print("\n\nGoodbye!")
                break
            except Exception as e:
                self.error(f"Error: {e}", code="UNEXPECTED_ERROR")