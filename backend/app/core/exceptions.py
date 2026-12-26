"""Service-layer domain errors.

Services raise these instead of HTTP exceptions: the API layer maps them to
HTTP responses centrally (see the handler in ``app.main``), while non-HTTP
callers (agent tools, the scheduler) treat them as ordinary exceptions.
"""


class DomainError(Exception):
    """Base class: an operation failure with a user-facing message."""

    status_code = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class BadRequest(DomainError):
    status_code = 400


class NotFound(DomainError):
    status_code = 404


class Conflict(DomainError):
    status_code = 409


class PayloadTooLarge(DomainError):
    status_code = 413


class InvalidInput(DomainError):
    status_code = 422
