"""Consistent exception hierarchy for LeadScope."""

from typing import Any


class LeadScopeError(Exception):
    """Base exception for all LeadScope domain and infrastructure errors."""

    error_code: str = "LEADSCOPE_ERROR"
    retryable: bool = False
    status_code: int = 500

    def __init__(
        self,
        message: str,
        *,
        error_code: str | None = None,
        retryable: bool | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if error_code is not None:
            self.error_code = error_code
        if retryable is not None:
            self.retryable = retryable
        if status_code is not None:
            self.status_code = status_code
        self.details = details or {}


class ConfigurationError(LeadScopeError):
    """Raised when required application configuration is invalid."""

    error_code = "CONFIGURATION_ERROR"
    retryable = False
    status_code = 400


class DomainValidationError(LeadScopeError):
    """Raised when a supplied domain fails normalization or validation."""

    error_code = "DOMAIN_VALIDATION_ERROR"
    retryable = False
    status_code = 400


class CrawlerError(LeadScopeError):
    """Raised when fetching or rendering a web page fails."""

    error_code = "CRAWLER_ERROR"
    retryable = True


class ProcessingError(LeadScopeError):
    """Raised when HTML cleaning or token optimization fails."""

    error_code = "PROCESSING_ERROR"
    retryable = False


class IntelligenceExtractionError(LeadScopeError):
    """Raised when LLM structured extraction fails or violates schema."""

    error_code = "INTELLIGENCE_EXTRACTION_ERROR"
    retryable = True


class DatabaseError(LeadScopeError):
    """Raised when SQLite/SQLAlchemy persistence fails."""

    error_code = "DATABASE_ERROR"
    retryable = False


class NotImplementedPhaseError(LeadScopeError):
    """Raised when invoking functionality planned for a later implementation phase."""

    error_code = "NOT_IMPLEMENTED_IN_PHASE"
    retryable = False
