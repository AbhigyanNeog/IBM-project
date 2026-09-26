"""Structured validation errors for Module 6 contract enforcement."""

from dataclasses import dataclass
from typing import Literal, Optional


ValidationLocation = Literal["envelope", "payload"]


@dataclass(frozen=True)
class ValidationErrorDetail:
    """Detailed metadata for a single schema contract violation."""

    location: ValidationLocation
    message_type: Optional[str]
    schema_version: Optional[str]
    field_path: str
    message: str
    validator: Optional[str] = None
    expected: Optional[str] = None

    def __str__(self) -> str:
        loc_str = self.location.upper()
        type_str = f" [{self.message_type}@{self.schema_version}]" if self.message_type else ""
        return f"[{loc_str}]{type_str} Field '{self.field_path}': {self.message}"


class ContractValidationError(Exception):
    """Exception raised when a message or payload fails JSON Schema contract validation."""

    def __init__(self, message: str, errors: list[ValidationErrorDetail]):
        super().__init__(message)
        self.errors = errors
        self.summary_message = message

    def __str__(self) -> str:
        error_lines = "\n  - ".join(str(err) for err in self.errors)
        return f"{self.summary_message}\nViolations ({len(self.errors)}):\n  - {error_lines}"
