"""CLI entry point implementation for LeadScope — Autonomous Company Intelligence Agent."""

import argparse
import json
import sys
from collections.abc import Sequence

from backend.app.core.config import get_settings
from backend.app.core.exceptions import DomainValidationError, NotImplementedPhaseError
from backend.app.core.logging import configure_logging, get_logger
from backend.app.database.session import init_db
from backend.app.schemas import DomainInput
from backend.app.utils.domain import normalize_and_deduplicate_domains

logger = get_logger(__name__)


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="leadscope",
        description="LeadScope — Autonomous Company Intelligence Agent CLI",
    )
    parser.add_argument(
        "--domains",
        nargs="+",
        metavar="DOMAIN",
        help="One or more company domains to research (e.g. postman.com supabase.com vapi.ai).",
    )
    parser.add_argument(
        "--output",
        default="outputs/output.json",
        help="Destination path for JSON export (available in later phases).",
    )
    parser.add_argument(
        "--init-db",
        action="store_true",
        help="Initialize the SQLite database and exit.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the LeadScope CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.LOG_LEVEL)

    if args.init_db:
        engine = init_db(settings.DATABASE_URL)
        engine.dispose()
        print("SQLite database initialized successfully.")
        return 0

    if not args.domains:
        parser.print_help()
        return 0

    try:
        normalized_domains = normalize_and_deduplicate_domains(args.domains)
        validated_inputs = [DomainInput(raw_input=d) for d in normalized_domains]
    except DomainValidationError as exc:
        logger.error("Domain validation failed", extra={"error": exc.message})
        print(f"Error: {exc.message}", file=sys.stderr)
        return 2

    # Phase 1 boundary: validate inputs and initialize DB, but do not fabricate results.
    engine = init_db(settings.DATABASE_URL)
    engine.dispose()

    phase_notice = NotImplementedPhaseError(
        "Autonomous crawling and LLM extraction are not implemented in Phase 1. "
        "Validated domains will be processed in Phase 2+.",
        details={
            "phase": 1,
            "validated_domains": [item.domain for item in validated_inputs],
            "planned_output": args.output,
        },
    )
    logger.warning(phase_notice.message, extra=phase_notice.details)
    print(
        json.dumps(
            {
                "status": "not_implemented",
                "error_code": phase_notice.error_code,
                "message": phase_notice.message,
                "validated_domains": [item.domain for item in validated_inputs],
            },
            indent=2,
        )
    )
    return 1
