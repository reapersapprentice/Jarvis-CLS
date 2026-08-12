"""Initialize config, logging, DB path, FAISS path; ensure dirs exist."""
import logging

from app.config import get_config
from app.logging_setup import setup_logging

logger = logging.getLogger(__name__)


def bootstrap(verbose: bool = False) -> None:
    # Load .env before anything reads os.environ
    try:
        from pathlib import Path

        from dotenv import load_dotenv
        env_path = Path(__file__).resolve().parent.parent / ".env"
        if env_path.exists():
            load_dotenv(env_path, override=False)
    except ImportError:
        pass
    setup_logging(logging.DEBUG if verbose else logging.INFO)
    get_config()
    from app.memory.sqlite_store import ensure_schema
    ensure_schema()
    try:
        from app.runtime_init import initialize_runtime
        initialize_runtime()
    except Exception as e:
        logger.debug("Runtime init skipped: %s", e)
    logger.info("Bootstrap complete")
