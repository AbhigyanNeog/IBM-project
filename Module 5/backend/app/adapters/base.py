"""Abstract Base Event Adapter for Module 5.

This interface enforces modularity: any peer module event format can be mapped into
canonical internal state updates without modifying the StateProjector engine.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional
from ..models.internal_state import StateDelta


class BaseEventAdapter(ABC):
    """Abstract adapter transforming an external message envelope into an internal StateDelta."""

    @abstractmethod
    def supported_message_type(self) -> str:
        """Returns the canonical message_type string handled by this adapter."""
        pass

    @abstractmethod
    def adapt(self, envelope: Dict[str, Any], current_version: int) -> Optional[StateDelta]:
        """Translates the message payload into a StateDelta.
        
        Returns None if the message does not alter canonical projected state.
        Must strictly preserve all identifiers and cryptographic hashes.
        """
        pass


class AdapterRegistry:
    """Registry managing pluggable adapters for different message schemas."""

    def __init__(self) -> None:
        self._adapters: Dict[str, BaseEventAdapter] = {}

    def register(self, adapter: BaseEventAdapter) -> None:
        """Registers an adapter for its declared message type."""
        self._adapters[adapter.supported_message_type()] = adapter

    def get_adapter(self, message_type: str) -> Optional[BaseEventAdapter]:
        """Retrieves an adapter for a given message type."""
        return self._adapters.get(message_type)

