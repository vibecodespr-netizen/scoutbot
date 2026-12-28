"""Application exceptions for ScoutBot."""


class ScoutBotError(Exception):
    """Base exception for ScoutBot errors."""


class ConfigurationError(ScoutBotError):
    """Raised when environment configuration is invalid."""


class CollectorError(ScoutBotError):
    """Raised when a collector fails in a non-recoverable way."""

    def __init__(self, collector_name: str, message: str):
        self.collector_name = collector_name
        super().__init__(f"[{collector_name}] {message}")


class CollectorSourceError(CollectorError):
    """Raised when an upstream source is unreachable or returns unusable data.

    Collectors are expected to catch transient upstream failures themselves
    (retries, backoff). This signals a source that is genuinely unavailable
    so the run summary can report it honestly.
    """


class DatabaseError(ScoutBotError):
    """Raised for database operational failures."""


class VerificationError(ScoutBotError):
    """Raised when the verification engine cannot complete."""
