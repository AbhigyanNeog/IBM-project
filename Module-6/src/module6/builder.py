"""Envelope builder helper for constructing standardized common envelopes."""

from datetime import datetime, timezone
from typing import Any, Optional
import uuid

from module6.errors import ContractValidationError
from module6.registry import MessageType, is_supported_version
from module6.validator import validate_message


def build_envelope(
    message_type: str | MessageType,
    payload: dict[str, Any],
    producer: str,
    run_id: str,
    correlation_id: Optional[str] = None,
    causation_id: Optional[str] = None,
    message_id: Optional[str] = None,
    produced_at: Optional[str] = None,
    schema_version: str = "1.0.0",
    validate: bool = True,
) -> dict[str, Any]:
    """Construct a standard Common Message Envelope wrapping a typed payload.

    Args:
        message_type: One of the 9 frozen message types.
        payload: Payload dictionary matching the message type schema.
        producer: Identifier of the producing module (e.g. 'module-1').
        run_id: Execution / operational run identifier.
        correlation_id: Lifecycle correlation identifier (auto-generated if omitted).
        causation_id: Parent trigger identifier (defaults to message_id if omitted).
        message_id: Unique message UUID (auto-generated UUIDv4 if omitted).
        produced_at: ISO 8601 UTC timestamp string (generated if omitted).
        schema_version: Schema contract version (default '1.0.0').
        validate: Whether to immediately run strict contract validation on the result.

    Returns:
        A dictionary representing the complete Common Message Envelope.

    Raises:
        ContractValidationError: If validation is enabled and the envelope or payload is invalid.
    """
    # Generate auto-values only when None was provided; never repair user-provided values
    msg_id = str(uuid.uuid4()) if message_id is None else message_id
    corr_id = str(uuid.uuid4()) if correlation_id is None else correlation_id
    cause_id = msg_id if causation_id is None else causation_id

    if produced_at is None:
        timestamp_str = datetime.now(timezone.utc).isoformat()
    else:
        timestamp_str = produced_at

    type_str = str(message_type.value if isinstance(message_type, MessageType) else message_type)

    envelope = {
        "message_id": msg_id,
        "message_type": type_str,
        "schema_version": schema_version,
        "run_id": run_id,
        "producer": producer,
        "produced_at": timestamp_str,
        "correlation_id": corr_id,
        "causation_id": cause_id,
        "payload": payload,
    }

    if validate:
        validate_message(envelope, raise_on_error=True)

    return envelope
