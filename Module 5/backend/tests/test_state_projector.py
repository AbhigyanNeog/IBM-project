"""Unit tests for StateProjector monotonic versioning and snapshotting.

Tests verify architectural mechanics without using dummy operational domain entities.
"""

from app.models.internal_state import StateDelta, StateOperation
from app.projector.state_projector import StateProjector


def test_initial_state_and_version() -> None:
    projector = StateProjector(operational_mode="offline")
    assert projector.stream_version == 0

    snapshot = projector.get_snapshot()
    assert snapshot.stream_version == 0
    assert snapshot.operational_mode == "offline"
    assert len(snapshot.entities) == 0
    assert len(snapshot.alerts) == 0
    assert len(snapshot.recommendations) == 0
    assert snapshot.state_hash.startswith("sha256:")


def test_monotonic_version_increment() -> None:
    projector = StateProjector()

    delta1 = StateDelta(
        delta_id="test-delta-1",
        from_version=0,
        to_version=1,
        entity_type="generic",
        entity_id="id-1",
        operation=StateOperation.UPSERT,
        timestamp="2026-10-30T10:00:00Z",
        payload_hash="sha256:abc",
        payload={},
    )
    committed1 = projector.apply_delta(delta1)
    assert committed1.from_version == 0
    assert committed1.to_version == 1
    assert projector.stream_version == 1

    delta2 = StateDelta(
        delta_id="test-delta-2",
        from_version=1,
        to_version=2,
        entity_type="generic",
        entity_id="id-2",
        operation=StateOperation.UPSERT,
        timestamp="2026-10-30T10:00:01Z",
        payload_hash="sha256:def",
        payload={},
    )
    committed2 = projector.apply_delta(delta2)
    assert committed2.from_version == 1
    assert committed2.to_version == 2
    assert projector.stream_version == 2


def test_delta_history_and_gap_detection() -> None:
    projector = StateProjector()

    # Apply 3 deltas
    for i in range(3):
        projector.apply_delta(
            StateDelta(
                delta_id=f"delta-{i}",
                from_version=i,
                to_version=i + 1,
                entity_type="generic",
                entity_id=f"id-{i}",
                operation=StateOperation.UPSERT,
                timestamp="2026-10-30T10:00:00Z",
                payload_hash="sha256:test",
                payload={},
            )
        )

    # In sync: version matches
    deltas = projector.get_deltas_since(3)
    assert deltas == []

    # One version behind: should return 1 delta
    deltas = projector.get_deltas_since(2)
    assert len(deltas) == 1
    assert deltas[0].from_version == 2

    # Two versions behind: should return 2 deltas
    deltas = projector.get_deltas_since(1)
    assert len(deltas) == 2

    # Ahead of server version: invalid, returns None
    assert projector.get_deltas_since(4) is None

