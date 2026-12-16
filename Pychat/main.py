#!/usr/bin/env python3
"""
Pyttai - AI Shell - Main entry point
"""

import sys
import os
from pathlib import Path
try:
    import readline  # This enables arrow keys/history in Unix-like systems
except ImportError:
    pass  # readline not available on Windows, but not needed there


# Add parent directory to path for development
sys.path.insert(0, str(Path(__file__).parent))
from lmchat.core.chat import ChatController
from lmchat.core.parser import preprocess_script
from lmchat.features import clipboard, file_input, file_ops


def main():
    """Main entry point"""
    import argparse
    
    # Parse command line arguments
    parser = argparse.ArgumentParser(description='Pyttai - AI Shell')
    parser.add_argument('-v', '--verbose', action='store_true',
                       help='Enable verbose output for debugging')
    parser.add_argument('-a', '--ass', action='store_true',
                       help='Assume endpoints work.')
    parser.add_argument('-q', '--quiet', action='store_true',
                       help='Suppress routine status output in non-interactive mode')
    parser.add_argument('-c', '--command', nargs='*',
                       help='Run in non-interactive command mode. Use "-" for stdin, file path to read from file, or command string')
    args = parser.parse_args()
    interactive = not args.command and sys.stdin.isatty()
    quiet = args.quiet and not interactive

    def status(*values, **kwargs):
        if not quiet:
            kwargs.setdefault('file', sys.stderr)
            print(*values, **kwargs)
    
    # Clear screen
    if not args.command:
        os.system('cls' if os.name == 'nt' else 'clear')
    else:
        status("Running Non-Interactively")
    
    # ASCII art header (optional)
    status("""
    ╔═══════════════════════════════╗
    ║       Pyttai - AI Shell       ║
    ╚═══════════════════════════════╝
    """)
    
    # Initialize chat controller with verbose flag
    chat = ChatController(verbose=args.verbose,
                          interactive=interactive, quiet=quiet)
    
    # Test connection
    if args.ass:
        status("Skipping Testing")
    else:
        status("Testing AI providers...", end="", flush=True)
        if not chat.test_connection():
            status(" FAILED")
            chat.error(
                "\nCannot connect to any AI provider",
                code="PROVIDER_CONNECTION_FAILED",
                suggestion="Check your provider configuration and ensure services are running.")
            sys.exit(1)
        status(" OK")
    
    # Register feature modules
    chat.register_feature(clipboard)
    chat.register_feature(file_input)
    chat.register_feature(file_ops)
    
    # Show basic info
    provider = chat.providers.get_current()
    if provider:
        status(f"\nActive Provider: {chat.providers.current_provider}")
        # if hasattr(provider, 'base_url'):
        #     print(f"Server: {provider.base_url}", file=sys.stderr)
        status(f"Model: {provider.config.get('model', 'default')}")
    status("\nType /help for commands, 'exit' to quit")
    status("-" * 40)

    # Handle non-interactive mode
    if args.command:
        status("\nRunning in command mode...")
        
        # Check if we have a single argument
        if len(args.command) == 1:
            command_input = args.command[0]
            
            # Read from stdin
            if command_input == '-':
                status("Reading from stdin...")
                try:
                    commands = sys.stdin.read().strip().split('\n')
                except KeyboardInterrupt:
                    chat.error("\nInterrupted while reading stdin",
                               code="INPUT_INTERRUPTED")
                    sys.exit(1)
            
            # Read from file
            elif os.path.exists(command_input):
                status(f"Reading from file: {command_input}")
                try:
                    with open(command_input, 'r', encoding='utf-8') as f:
                        commands = f.read().strip().split('\n')
                except Exception as e:
                    chat.error(f"Error reading file: {e}", code="INPUT_READ_ERROR")
                    sys.exit(1)
            
            # Single command
            else:
                commands = [command_input]
        else:
            # Multiple arguments - join as single command
            commands = [' '.join(args.command)]
        
        # Script preprocessing: drop # comments, join \ continuations
        commands = preprocess_script(commands)

        # Execute each command
        for cmd in commands:
            if cmd.strip():  # Skip empty lines
                status(f"\n> {cmd}")
                result = chat.process_input(cmd.strip())
                if chat.budget_aborted:
                    sys.exit(1)
                if args.verbose is True:
                    chat.logger.debug("event=command_processed result=%s", result)
                if not result:
                    break
        
        # Exit after processing
        sys.exit(0)
    
    # Main interaction loop
    while True and not args.command:
        try:
            # Custom prompt with color (if terminal supports it)
            if sys.platform != 'win32':
                prompt = "\n\033[93mYou:\033[0m "  # Yellow color
            else:
                prompt = "\nYou: "
            
            user_input = input(prompt)
            
            # Process input
            result = chat.process_input(user_input)
            if chat.budget_aborted:
                sys.exit(1)
            if not result:
                status("\nGoodbye! 👋")
                break
                
        except KeyboardInterrupt:
            break
        except EOFError:
            # Handle Ctrl+D
            status("End of input detected. Exiting...")
            break
        except Exception as e:
            chat.error(f"\nUnexpected error: {e}", code="UNEXPECTED_ERROR")
            status("Type 'exit' to quit or press Enter to continue...")

if __name__ == "__main__":
    main()