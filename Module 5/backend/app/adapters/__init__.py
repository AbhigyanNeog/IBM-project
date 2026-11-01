"""Event adapters for translating external cross-module messages."""

from .base import BaseEventAdapter, AdapterRegistry
from .upstream_adapters import (
    SourceFrameAdapter,
    UnitEventAdapter,
    DomainAlertAdapter,
    RecommendationAdapter,
    normalize_module1_source,
    normalize_module1_event,
    normalize_module2_event,
    normalize_module3_alert,
    extract_entity_from_module3_alert,
    normalize_module4_recommendation,
)

__all__ = [
    "BaseEventAdapter",
    "AdapterRegistry",
    "SourceFrameAdapter",
    "UnitEventAdapter",
    "DomainAlertAdapter",
    "RecommendationAdapter",
    "normalize_module1_source",
    "normalize_module1_event",
    "normalize_module2_event",
    "normalize_module3_alert",
    "extract_entity_from_module3_alert",
    "normalize_module4_recommendation",
]
