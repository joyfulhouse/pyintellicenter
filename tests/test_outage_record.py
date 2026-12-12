"""Tests for ICConnectionHandler.last_outage (issue #132)."""

from __future__ import annotations

import asyncio
from datetime import UTC
from unittest.mock import AsyncMock, MagicMock

import pytest

from pyintellicenter import ICConnectionHandler, ICConnectionMetrics, ICOutage


@pytest.fixture
def mock_controller() -> MagicMock:
    controller = MagicMock()
    controller.start = AsyncMock()
    controller.stop = AsyncMock()
    controller.host = "192.0.2.1"
    controller._metrics = ICConnectionMetrics()
    controller.set_disconnected_callback = MagicMock()
    controller.connected = False
    return controller


async def _settle(handler: ICConnectionHandler) -> None:
    for _ in range(50):
        await asyncio.sleep(0.01)
        if handler._starter_task is None or handler._starter_task.done():
            return


@pytest.mark.asyncio
async def test_initial_connect_is_not_an_outage(mock_controller: MagicMock) -> None:
    handler = ICConnectionHandler(mock_controller, time_between_reconnects=0)
    await handler.start()
    assert handler.last_outage is None
    await handler.astop()


@pytest.mark.asyncio
async def test_outage_recorded_and_visible_inside_on_reconnected(
    mock_controller: MagicMock,
) -> None:
    handler = ICConnectionHandler(
        mock_controller, time_between_reconnects=0, disconnect_debounce_time=0
    )
    seen: list[ICOutage | None] = []
    handler.on_reconnected = lambda _ctrl: seen.append(handler.last_outage)
    await handler.start()

    # Two failed attempts, then success.
    mock_controller.start.side_effect = [OSError("down"), OSError("down"), None]
    handler._on_disconnect(mock_controller, OSError("reset"))
    # A second disconnect path for the same dead link must not restart the clock.
    first_start = handler._outage_started
    handler._on_disconnect(mock_controller, None)
    assert handler._outage_started == first_start

    for _ in range(100):
        await asyncio.sleep(0.02)
        if seen:
            break

    assert len(seen) == 1
    outage = seen[0]
    assert outage is not None
    assert outage is handler.last_outage
    assert outage.reconnect_attempts == 2
    assert outage.duration >= 0
    assert outage.disconnected_at.tzinfo is UTC
    assert outage.reconnected_at >= outage.disconnected_at
    assert handler._outage_started is None
    await handler.astop()


@pytest.mark.asyncio
async def test_stop_discards_open_outage_but_keeps_last(mock_controller: MagicMock) -> None:
    handler = ICConnectionHandler(
        mock_controller, time_between_reconnects=0, disconnect_debounce_time=0
    )
    await handler.start()
    handler._on_disconnect(mock_controller, OSError("reset"))
    await _settle(handler)
    completed = handler.last_outage
    assert completed is not None

    mock_controller.start.side_effect = OSError("down")
    handler._on_disconnect(mock_controller, OSError("reset"))
    assert handler._outage_started is not None
    handler.stop()
    assert handler._outage_started is None
    assert handler.last_outage is completed
    await handler.astop()


def test_outage_is_frozen() -> None:
    from dataclasses import FrozenInstanceError
    from datetime import datetime

    now = datetime.now(UTC)
    outage = ICOutage(now, now, 0.0, 0)
    with pytest.raises(FrozenInstanceError):
        outage.duration = 1.0  # type: ignore[misc]
