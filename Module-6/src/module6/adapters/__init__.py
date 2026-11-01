"""Module 6 Integration Adapters.

Connectors and adapters bridging external module artifacts and streams into
the authoritative Module 6 NATS JetStream integration bus.
"""

from module6.adapters.module1_adapter import (
    Module1Adapter,
    Module1AdapterConfig,
    AdapterSyncSummary,
    AdapterFileStats,
)
from module6.adapters.module2_adapter import (
    Module2Adapter,
    Module2AdapterConfig,
    AdapterTelemetry,
)
from module6.adapters.module3_adapter import (
    Module3Adapter,
    Module3AdapterConfig,
    Module3Telemetry,
)
from module6.adapters.module4_adapter import (
    Module4Adapter,
    Module4AdapterConfig,
    Module4Telemetry,
)
from module6.adapters.module5_adapter import (
    Module5Adapter,
    Module5AdapterConfig,
    Module5Telemetry,
    SharedOperationalPicture,
)

__all__ = [
    "Module1Adapter",
    "Module1AdapterConfig",
    "AdapterSyncSummary",
    "AdapterFileStats",
    "Module2Adapter",
    "Module2AdapterConfig",
    "AdapterTelemetry",
    "Module3Adapter",
    "Module3AdapterConfig",
    "Module3Telemetry",
    "Module4Adapter",
    "Module4AdapterConfig",
    "Module4Telemetry",
    "Module5Adapter",
    "Module5AdapterConfig",
    "Module5Telemetry",
    "SharedOperationalPicture",
]
