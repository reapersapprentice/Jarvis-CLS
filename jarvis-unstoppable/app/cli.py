"""Headless: python -m app.cli run."""
import argparse
import logging
import sys

from app.bootstrap import bootstrap
from app.pipeline import process_utterance, set_duplex
from app.skills import register_all
from app.supervisor import (
    start_ambient_agent,
    start_bridge,
    start_conversation_indexer,
    start_duplex,
    start_health_monitor,
    start_health_narrator,
    start_resilience,
    start_safety_monitor,
    start_scheduler,
    start_screen_watcher,
    start_world_state,
)


def run() -> None:
    bootstrap(verbose="--verbose" in sys.argv)
    # First run on an interactive terminal: let the user pick how JARVIS
    # addresses them (a preset or their own word/name). Skipped when piped or
    # already configured, so automated/headless launches never block.
    from app.persona import choose_user_address_interactive, is_address_configured
    if not is_address_configured() and sys.stdin.isatty():
        choose_user_address_interactive()
    register_all()
    duplex = start_duplex(on_final_transcript=lambda t, c: process_utterance(t, c, speak_callback=None))
    set_duplex(duplex)
    start_bridge()
    start_scheduler()
    start_health_monitor()

    # --- JARVIS platform subsystems ---
    start_world_state()
    start_health_narrator()
    start_resilience()
    start_ambient_agent()
    start_safety_monitor()
    start_screen_watcher()
    start_conversation_indexer()
    logging.getLogger(__name__).info("Headless running — all subsystems active. Press Ctrl+C to exit.")
    try:
        while True:
            import time
            time.sleep(1)
    except KeyboardInterrupt:
        from app.supervisor import stop_all
        stop_all()


def set_address() -> None:
    """Interactively choose how JARVIS addresses you, and save it."""
    from app.persona import choose_user_address_interactive
    choose_user_address_interactive()


def main() -> None:
    parser = argparse.ArgumentParser(prog="jarvis")
    parser.add_argument("command", nargs="?", help="run | set-address")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    if args.command == "set-address":
        set_address()
    elif args.command == "run" or (not args.command and len(sys.argv) == 1):
        run()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
