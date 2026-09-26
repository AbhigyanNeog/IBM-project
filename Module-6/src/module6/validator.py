"""Authoritative JSON Schema contract validator for Module 6."""

from typing import Any, Optional
import jsonschema
from jsonschema import FormatChecker
from jsonschema.validators import validator_for

from module6.errors import ContractValidationError, ValidationErrorDetail
from module6.registry import (
    MessageType,
    SUPPORTED_SCHEMA_VERSIONS,
    get_envelope_schema,
    get_payload_schema,
    is_supported_version,
)


def _format_field_path(prefix: str, error: jsonschema.ValidationError) -> str:
    """Format a human-readable property path from a jsonschema error."""
    path_segments = [str(p) for p in error.path]
    if not path_segments:
        # For missing required properties, path is empty but validator_value contains the required list
        if error.validator == "required" and isinstance(error.message, str):
            # Extract property name from message: "'xyz' is a required property"
            if "'" in error.message:
                missing_prop = error.message.split("'")[1]
                return f"{prefix}.{missing_prop}" if prefix else missing_prop
        return prefix if prefix else "root"

    joined = ".".join(path_segments)
    return f"{prefix}.{joined}" if prefix else joined


def validate_payload(
    message_type: str | MessageType,
    payload: Any,
    schema_version: str = "1.0.0",
    raise_on_error: bool = True,
) -> list[ValidationErrorDetail]:
    """Validate a message payload against its specific frozen schema contract.

    Args:
        message_type: One of the 9 frozen message types.
        payload: The payload object to validate.
        schema_version: The schema version (must be supported).
        raise_on_error: If True, raises ContractValidationError when invalid.

    Returns:
        A list of ValidationErrorDetail objects (empty if valid).
    """
    errors: list[ValidationErrorDetail] = []
    type_str = str(message_type.value if isinstance(message_type, MessageType) else message_type)

    # 1. Verify schema version support
    if not is_supported_version(schema_version):
        errors.append(
            ValidationErrorDetail(
                location="payload",
                message_type=type_str,
                schema_version=schema_version,
                field_path="schema_version",
                message=f"Unsupported schema version '{schema_version}'. Supported: {sorted(list(SUPPORTED_SCHEMA_VERSIONS))}",
                validator="supported_version",
            )
        )
        if raise_on_error:
            raise ContractValidationError(
                f"Payload contract validation failed for {type_str}: unsupported schema version '{schema_version}'",
                errors,
            )
        return errors

    # 2. Verify message type validity
    try:
        msg_type_enum = MessageType(type_str)
    except ValueError:
        errors.append(
            ValidationErrorDetail(
                location="payload",
                message_type=type_str,
                schema_version=schema_version,
                field_path="message_type",
                message=f"Unknown or non-frozen message type '{type_str}'. Must be one of {[m.value for m in MessageType]}",
                validator="enum",
            )
        )
        if raise_on_error:
            raise ContractValidationError(
                f"Payload contract validation failed: unknown message type '{type_str}'",
                errors,
            )
        return errors

    # 3. Payload must be a dict
    if not isinstance(payload, dict):
        errors.append(
            ValidationErrorDetail(
                location="payload",
                message_type=type_str,
                schema_version=schema_version,
                field_path="payload",
                message=f"Payload must be a JSON object, got {type(payload).__name__}",
                validator="type",
            )
        )
        if raise_on_error:
            raise ContractValidationError(
                f"Payload contract validation failed for {type_str}: payload is not an object",
                errors,
            )
        return errors

    # 4. Authoritative JSON Schema validation
    schema = get_payload_schema(msg_type_enum)
    validator_cls = validator_for(schema)
    validator = validator_cls(schema, format_checker=FormatChecker())

    for err in sorted(validator.iter_errors(payload), key=lambda e: str(e.path)):
        errors.append(
            ValidationErrorDetail(
                location="payload",
                message_type=type_str,
                schema_version=schema_version,
                field_path=_format_field_path("payload", err),
                message=err.message,
                validator=err.validator,
            )
        )

    if raise_on_error and errors:
        raise ContractValidationError(
            f"Payload validation failed for {type_str} (v{schema_version}) with {len(errors)} error(s)",
            errors,
        )

    return errors


def validate_envelope(
    envelope: Any,
    raise_on_error: bool = True,
) -> list[ValidationErrorDetail]:
    """Validate the common message envelope structure without checking the payload body.

    Args:
        envelope: Dictionary containing the message envelope.
        raise_on_error: If True, raises ContractValidationError when invalid.

    Returns:
        A list of ValidationErrorDetail objects (empty if valid).
    """
    errors: list[ValidationErrorDetail] = []

    if not isinstance(envelope, dict):
        errors.append(
            ValidationErrorDetail(
                location="envelope",
                message_type=None,
                schema_version=None,
                field_path="envelope",
                message=f"Message envelope must be a JSON object, got {type(envelope).__name__}",
                validator="type",
            )
        )
        if raise_on_error:
            raise ContractValidationError(
                "Envelope validation failed: envelope is not an object",
                errors,
            )
        return errors

    msg_type = envelope.get("message_type")
    schema_version = envelope.get("schema_version")

    # Authoritative envelope schema check
    envelope_schema = get_envelope_schema()
    validator_cls = validator_for(envelope_schema)
    validator = validator_cls(envelope_schema, format_checker=FormatChecker())

    for err in sorted(validator.iter_errors(envelope), key=lambda e: str(e.path)):
        errors.append(
            ValidationErrorDetail(
                location="envelope",
                message_type=str(msg_type) if msg_type is not None else None,
                schema_version=str(schema_version) if schema_version is not None else None,
                field_path=_format_field_path("envelope", err),
                message=err.message,
                validator=err.validator,
            )
        )

    # Check for supported schema version
    if schema_version is not None and not is_supported_version(str(schema_version)):
        errors.append(
            ValidationErrorDetail(
                location="envelope",
                message_type=str(msg_type) if msg_type is not None else None,
                schema_version=str(schema_version),
                field_path="envelope.schema_version",
                message=f"Unsupported schema version '{schema_version}'. Supported: {sorted(list(SUPPORTED_SCHEMA_VERSIONS))}",
                validator="supported_version",
            )
        )

    if raise_on_error and errors:
        raise ContractValidationError(
            f"Envelope validation failed with {len(errors)} error(s)",
            errors,
        )

    return errors


def validate_message(
    message: Any,
    raise_on_error: bool = True,
) -> tuple[bool, list[ValidationErrorDetail]]:
    """Validate a complete message (both common envelope and typed payload).

    Args:
        message: Complete message dictionary.
        raise_on_error: If True, raises ContractValidationError if any violations exist.

    Returns:
        A tuple of (is_valid: bool, errors: list[ValidationErrorDetail]).
    """
    errors: list[ValidationErrorDetail] = []

    # 1. Validate envelope structure
    envelope_errors = validate_envelope(message, raise_on_error=False)
    errors.extend(envelope_errors)

    # 2. If message is a dict and has message_type, validate payload
    if isinstance(message, dict):
        msg_type = message.get("message_type")
        schema_version = message.get("schema_version", "1.0.0")
        payload = message.get("payload")

        # Only validate payload if message_type is recognized and payload is present
        if msg_type is not None and payload is not None:
            payload_errors = validate_payload(
                message_type=msg_type,
                payload=payload,
                schema_version=str(schema_version),
                raise_on_error=False,
            )
            errors.extend(payload_errors)

    is_valid = len(errors) == 0

    if raise_on_error and not is_valid:
        msg_type_str = message.get("message_type", "Unknown") if isinstance(message, dict) else "Unknown"
        raise ContractValidationError(
            f"Message contract validation failed for {msg_type_str} with {len(errors)} violation(s)",
            errors,
        )

    return is_valid, errors
