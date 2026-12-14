"""Public exception hierarchy."""
class CommonJSONError(ValueError):
    """Base error for invalid common JSON data."""

class IdentifierError(CommonJSONError):
    """Invalid or noncanonical identifier."""

class SerializationError(CommonJSONError):
    """Invalid JSON serialization input."""
