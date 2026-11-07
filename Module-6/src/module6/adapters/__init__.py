"""Module 6 Integration Adapters.

Connectors and adapters bridging external module artifacts and streams into
the authoritative Module 6 NATS JetStream integration bus.
"""

try:
    from module6.adapters.module1_adapter import (
        Module1Adapter,
        Module1AdapterConfig,
        AdapterSyncSummary,
        AdapterFileStats,
    )
except ImportError:
    Module1Adapter = None
    Module1AdapterConfig = None
    AdapterSyncSummary = None
    AdapterFileStats = None

try:
    from module6.adapters.module2_adapter import (
        Module2Adapter,
        Module2AdapterConfig,
        AdapterTelemetry,
    )
except ImportError:
    Module2Adapter = None
    Module2AdapterConfig = None
    AdapterTelemetry = None

try:
    from module6.adapters.module3_adapter import (
        Module3Adapter,
        Module3AdapterConfig,
        Module3Telemetry,
    )
except ImportError:
    Module3Adapter = None
    Module3AdapterConfig = None
    Module3Telemetry = None

try:
    from module6.adapters.module4_adapter import (
        Module4Adapter,
        Module4AdapterConfig,
        Module4Telemetry,
    )
except ImportError:
    Module4Adapter = None
    Module4AdapterConfig = None
    Module4Telemetry = None

try:
    from module6.adapters.module5_adapter import (
        Module5Adapter,
        Module5AdapterConfig,
        Module5Telemetry,
        SharedOperationalPicture,
    )
except ImportError:
    Module5Adapter = None
    Module5AdapterConfig = None
    Module5Telemetry = None
    SharedOperationalPicture = None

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
