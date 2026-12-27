import json
import logging

from backend.app.core.logging import StructuredFormatter


def test_nested_context_redacts_provider_keys() -> None:
    key = "tvly-" + "a" * 24
    record = logging.makeLogRecord({"msg": "request", "metadata": {"keys": [key]}})
    line = StructuredFormatter().format(record)
    assert key not in line
    assert json.loads(line)["context"]["metadata"]["keys"] == ["[REDACTED]"]
