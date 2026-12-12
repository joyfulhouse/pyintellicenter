"""Controller classes for Pentair IntelliCenter.

This module provides controller classes that manage communication
with the Pentair IntelliCenter system using modern asyncio patterns.

Classes:
    ICBaseController: Basic connection and command handling
    ICModelController: Extends ICBaseController with PoolModel management
    ICConnectionHandler: Manages reconnection with exponential backoff
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import logging
import math
import time
from bisect import bisect_right
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar, Protocol, runtime_checkable

from ._mixins import (
    _BodyMixin,
    _ChemistryMixin,
    _CircuitGroupMixin,
    _CoverMixin,
    _HeaterMixin,
    _LightMixin,
    _PumpMixin,
    _ScheduleMixin,
    _SensorMixin,
    _SystemMixin,
)

# Backward-compatible re-exports: these chemistry validation constants now live in
# ._mixins.chemistry but were historically importable from this module
# (pyintellicenter.controller.<CONST>). Re-export them with redundant aliases so
# the original import path keeps working and consumers are not broken.
from ._mixins.chemistry import (
    ALKALINITY_MAX as ALKALINITY_MAX,
)
from ._mixins.chemistry import (
    ALKALINITY_MIN as ALKALINITY_MIN,
)
from ._mixins.chemistry import (
    CALCIUM_HARDNESS_MAX as CALCIUM_HARDNESS_MAX,
)
from ._mixins.chemistry import (
    CALCIUM_HARDNESS_MIN as CALCIUM_HARDNESS_MIN,
)
from ._mixins.chemistry import (
    CHLORINATOR_PERCENT_MAX as CHLORINATOR_PERCENT_MAX,
)
from ._mixins.chemistry import (
    CHLORINATOR_PERCENT_MIN as CHLORINATOR_PERCENT_MIN,
)
from ._mixins.chemistry import (
    CYANURIC_ACID_MAX as CYANURIC_ACID_MAX,
)
from ._mixins.chemistry import (
    CYANURIC_ACID_MIN as CYANURIC_ACID_MIN,
)
from ._mixins.chemistry import (
    ORP_MAX as ORP_MAX,
)
from ._mixins.chemistry import (
    ORP_MIN as ORP_MIN,
)
from ._mixins.chemistry import (
    PH_MAX as PH_MAX,
)
from ._mixins.chemistry import (
    PH_MIN as PH_MIN,
)
from ._mixins.chemistry import (
    PH_STEP as PH_STEP,
)

# Backward-compatible re-exports of attribute/type constants. These names were all
# importable from this module (pyintellicenter.controller.<NAME>) before the helper
# methods that used them were extracted into ._mixins. The extraction moved their
# only local uses out of controller.py, but the module namespace must stay stable
# for any consumer importing them from here. Re-export with redundant aliases
# (NAME as NAME) so the names are intentional public re-exports rather than unused
# imports. (Names still used locally above are intentionally not repeated here.)
# Guarded by tests/test_controller_namespace_compat.py.
from .attributes import (
    ACT_ATTR as ACT_ATTR,
)
from .attributes import (
    ALK_ATTR as ALK_ATTR,
)
from .attributes import (
    ASSIGN_ATTR as ASSIGN_ATTR,
)
from .attributes import (
    BODY_ATTR as BODY_ATTR,
)
from .attributes import (
    BODY_TYPE as BODY_TYPE,
)
from .attributes import (
    CALC_ATTR as CALC_ATTR,
)
from .attributes import (
    CHEM_TYPE as CHEM_TYPE,
)
from .attributes import (
    CIRCGRP_TYPE as CIRCGRP_TYPE,
)
from .attributes import (
    CIRCUIT_ATTR as CIRCUIT_ATTR,
)
from .attributes import (
    CIRCUIT_TYPE as CIRCUIT_TYPE,
)
from .attributes import (
    CYACID_ATTR as CYACID_ATTR,
)
from .attributes import (
    EXTINSTR_TYPE as EXTINSTR_TYPE,
)
from .attributes import (
    GPM_ATTR as GPM_ATTR,
)
from .attributes import (
    HEATER_ATTR as HEATER_ATTR,
)
from .attributes import (
    HEATER_TYPE as HEATER_TYPE,
)
from .attributes import (
    HITMP_ATTR as HITMP_ATTR,
)
from .attributes import (
    HTMODE_ATTR as HTMODE_ATTR,
)
from .attributes import (
    LIGHT_EFFECTS as LIGHT_EFFECTS,
)
from .attributes import (
    LOTMP_ATTR as LOTMP_ATTR,
)
from .attributes import (
    MAX_ATTR as MAX_ATTR,
)
from .attributes import (
    MAXF_ATTR as MAXF_ATTR,
)
from .attributes import (
    MIN_ATTR as MIN_ATTR,
)
from .attributes import (
    MINF_ATTR as MINF_ATTR,
)
from .attributes import (
    MODE_ATTR,
    OBJTYP_ATTR,
    PARENT_ATTR,
    PROPNAME_ATTR,
    SNAME_ATTR,
    STATUS_ATTR,
    STATUS_OFF,
    STATUS_ON,
    SUBTYP_ATTR,
    SYSTEM_TYPE,
    VER_ATTR,
)
from .attributes import (
    NULL_OBJNAM as NULL_OBJNAM,
)
from .attributes import (
    ORPHI_ATTR as ORPHI_ATTR,
)
from .attributes import (
    ORPLO_ATTR as ORPLO_ATTR,
)
from .attributes import (
    ORPSET_ATTR as ORPSET_ATTR,
)
from .attributes import (
    ORPVAL_ATTR as ORPVAL_ATTR,
)
from .attributes import (
    PHHI_ATTR as PHHI_ATTR,
)
from .attributes import (
    PHLO_ATTR as PHLO_ATTR,
)
from .attributes import (
    PHSET_ATTR as PHSET_ATTR,
)
from .attributes import (
    PHVAL_ATTR as PHVAL_ATTR,
)
from .attributes import (
    PMPCIRC_TYPE as PMPCIRC_TYPE,
)
from .attributes import (
    PRIM_ATTR as PRIM_ATTR,
)
from .attributes import (
    PUMP_STATUS_ON as PUMP_STATUS_ON,
)
from .attributes import (
    PUMP_TYPE as PUMP_TYPE,
)
from .attributes import (
    PWR_ATTR as PWR_ATTR,
)
from .attributes import (
    QUALTY_ATTR as QUALTY_ATTR,
)
from .attributes import (
    RPM_ATTR as RPM_ATTR,
)
from .attributes import (
    SALT_ATTR as SALT_ATTR,
)
from .attributes import (
    SCHED_TYPE as SCHED_TYPE,
)
from .attributes import (
    SEC_ATTR as SEC_ATTR,
)
from .attributes import (
    SELECT_ATTR as SELECT_ATTR,
)
from .attributes import (
    SENSE_TYPE as SENSE_TYPE,
)
from .attributes import (
    SOURCE_ATTR as SOURCE_ATTR,
)
from .attributes import (
    SPEED_ATTR as SPEED_ATTR,
)
from .attributes import (
    SUPER_ATTR as SUPER_ATTR,
)
from .attributes import (
    TEMP_ATTR as TEMP_ATTR,
)
from .attributes import (
    USE_ATTR as USE_ATTR,
)
from .attributes import (
    VACFLO_ATTR as VACFLO_ATTR,
)
from .attributes import (
    VALVE_TYPE as VALVE_TYPE,
)
from .attributes import (
    HeaterType as HeaterType,
)
from .connection import DEFAULT_TCP_PORT, DEFAULT_WEBSOCKET_PORT, ICConnection, TransportType
from .exceptions import ICCommandError, ICConnectionError, ICError, ICResponseError, ICTimeoutError
from .firmware import FirmwareUpdateState, _FirmwareLifecycle

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Mapping
    from contextlib import AbstractAsyncContextManager

    from .model import PoolModel, PoolObject
    from .types import ObjectEntry

_LOGGER = logging.getLogger(__name__)

# Configuration constants
MAX_ATTRIBUTES_PER_QUERY = 50  # Maximum attributes per query batch
# Backoff between retries of a runtime monitor subscription (see
# ICModelController._drain_pending_monitor): doubles per failed attempt.
MONITOR_RETRY_BASE_DELAY = 1.0
MONITOR_RETRY_MAX_DELAY = 60.0


@dataclass
class ICConnectionMetrics:
    """Tracks connection metrics for observability."""

    requests_sent: int = 0
    requests_completed: int = 0
    requests_failed: int = 0
    reconnect_attempts: int = 0
    successful_connects: int = 0

    def to_dict(self) -> dict[str, int]:
        """Return metrics as a dictionary."""
        return asdict(self)

    def __repr__(self) -> str:
        return (
            f"ICConnectionMetrics(sent={self.requests_sent}, "
            f"completed={self.requests_completed}, failed={self.requests_failed})"
        )


@dataclass(frozen=True)
class ICOutage:
    """One completed transport outage, as seen by :class:`ICConnectionHandler`.

    An outage starts at the first disconnect of an established connection and
    ends when a reconnect attempt succeeds. It describes the *client's* view of
    the link only: IntelliCenter firmware 1.064 exposes no boot counter,
    uptime, or session epoch (see ``docs/LIGHT_COLOR_STATE.md``), so an outage
    cannot be classified as a panel reboot/power loss versus a network
    interruption. Consumers that hold state the panel cannot re-measure (for
    example GloBrite colour position) should treat *any* outage as a possible
    panel restart, optionally thresholding on :attr:`duration`.

    Attributes:
        disconnected_at: Wall-clock UTC time the disconnect was observed.
        reconnected_at: Wall-clock UTC time the reconnect completed.
        duration: Elapsed seconds between the two, from the monotonic clock
            (unaffected by wall-clock adjustments).
        reconnect_attempts: Failed attempts before the successful one.
    """

    disconnected_at: datetime
    reconnected_at: datetime
    duration: float
    reconnect_attempts: int


@dataclass
class _PendingRequest:
    """A pending property change request waiting to be sent.

    Used internally by ICModelController for request coalescing.
    Multiple requests for the same (objnam, attribute) are merged,
    with the latest value winning.
    """

    changes: dict[str, dict[str, str]]
    future: asyncio.Future[dict[str, Any]] = field(default_factory=asyncio.Future)


class ICSystemInfo:
    """Represents system information from IntelliCenter.

    Contains metadata like software version, temperature units,
    and a unique identifier.
    """

    ATTRIBUTES_LIST: ClassVar[list[str]] = [
        PROPNAME_ATTR,
        VER_ATTR,
        MODE_ATTR,
        SNAME_ATTR,
    ]

    def __init__(self, objnam: str, params: dict[str, Any]) -> None:
        # Lazy import to avoid loading hashlib at module level
        from hashlib import blake2b

        self._objnam = objnam
        self._prop_name: str = params[PROPNAME_ATTR]
        self._sw_version: str = params[VER_ATTR]
        self._mode: str = params[MODE_ATTR]

        # Generate unique ID from system name
        h = blake2b(digest_size=8)
        h.update(params[SNAME_ATTR].encode())
        self._unique_id = h.hexdigest()

    def __repr__(self) -> str:
        return (
            f"ICSystemInfo(objnam={self._objnam!r}, prop_name={self._prop_name!r}, "
            f"version={self._sw_version!r}, metric={self.uses_metric})"
        )

    @property
    def prop_name(self) -> str:
        """Return the property name."""
        return self._prop_name

    @property
    def sw_version(self) -> str:
        """Return the software version."""
        return self._sw_version

    @property
    def uses_metric(self) -> bool:
        """Return True if system uses metric units."""
        return self._mode == "METRIC"

    @property
    def unique_id(self) -> str:
        """Return unique identifier for this system."""
        return self._unique_id

    @property
    def objnam(self) -> str:
        """Return the object name."""
        return self._objnam

    def update(self, updates: dict[str, Any]) -> None:
        """Update system info from attribute changes."""
        if PROPNAME_ATTR in updates:
            self._prop_name = updates[PROPNAME_ATTR]
        if VER_ATTR in updates:
            self._sw_version = updates[VER_ATTR]
        if MODE_ATTR in updates:
            self._mode = updates[MODE_ATTR]


def prune(obj: Any) -> Any:
    """Remove undefined parameters (where key == value) from object tree."""
    if isinstance(obj, list):
        return [prune(item) for item in obj]
    if isinstance(obj, dict):
        return {k: prune(v) for k, v in obj.items() if k != v}
    return obj


@dataclass
class _RequestContext:
    """Context for tracking a single request's metrics."""

    metrics: ICConnectionMetrics
    success: bool = field(default=False, init=False)

    def __enter__(self) -> _RequestContext:
        self.metrics.requests_sent += 1
        return self

    def __exit__(self, exc_type: type | None, exc_val: Exception | None, exc_tb: Any) -> None:
        if exc_type is None:
            self.metrics.requests_completed += 1
        else:
            self.metrics.requests_failed += 1


class ICBaseController:
    """Controller for communicating with IntelliCenter.

    Uses modern asyncio streams for clean, efficient communication.
    """

    def __init__(
        self,
        host: str,
        port: int | None = None,
        keepalive_interval: float | None = None,
        transport: TransportType = "tcp",
        notification_batching: bool = True,
    ) -> None:
        """Initialize the controller.

        Args:
            host: IP address or hostname of IntelliCenter
            port: Port number (default: 6681 for TCP, 6680 for WebSocket)
            keepalive_interval: Seconds between keepalive requests
            transport: Transport type - "tcp" or "websocket" (default: "tcp")
            notification_batching: Forwarded to ``ICConnection``. ``True``
                (default) batches NotifyList notifications; pass ``False`` to
                opt back into per-frame delivery.
        """
        self._host = host
        self._transport = transport
        self._notification_batching = notification_batching
        self._port = (
            port
            if port is not None
            else (DEFAULT_WEBSOCKET_PORT if transport == "websocket" else DEFAULT_TCP_PORT)
        )
        self._keepalive_interval = keepalive_interval or 90.0

        # Connection
        self._connection: ICConnection | None = None
        self._system_info: ICSystemInfo | None = None

        # Callbacks
        self._disconnected_callback: Callable[[ICBaseController, Exception | None], None] | None = (
            None
        )

        # Metrics
        self._metrics = ICConnectionMetrics()
        self._firmware = _FirmwareLifecycle(self)

        # Object writes share one controller-wide mutation lifecycle. Color Sync
        # marks its long-running lifecycle pending before waiting for older
        # admitted writers, then authorizes its captured-connection requests with
        # one unforgeable identity token.
        self._mutation_lock = asyncio.Lock()
        self._mutation_owner: asyncio.Task[Any] | None = None
        self._light_group_mutation_pending = False
        self._light_group_mutation_lease: object | None = None

    def __repr__(self) -> str:
        return (
            f"ICBaseController(host={self._host!r}, port={self._port}, "
            f"transport={self._transport!r}, connected={self.connected})"
        )

    @property
    def host(self) -> str:
        """Return the host address."""
        return self._host

    @property
    def transport(self) -> TransportType:
        """Return the transport type."""
        return self._transport

    @property
    def metrics(self) -> ICConnectionMetrics:
        """Return connection metrics."""
        return self._metrics

    @property
    def system_info(self) -> ICSystemInfo | None:
        """Return cached system information."""
        return self._system_info

    @property
    def connected(self) -> bool:
        """Return True if connected."""
        return self._connection is not None and self._connection.connected

    @property
    def firmware_update(self) -> FirmwareUpdateState:
        """Return raw firmware observations and evidence-gated capabilities."""
        return self._firmware.state

    async def request_firmware_install(
        self, target_version: str, *, verification_timeout: float = 600.0
    ) -> FirmwareUpdateState:
        """Request once under a validated contract; no contracts currently ship.

        Acknowledgement is not completion. Timeout/cancellation never replays
        the request. Use a fresh verification read to resolve an uncertain result.
        """
        return await self._firmware.request_install(target_version, verification_timeout)

    async def _send_firmware_request(
        self, connection: ICConnection, command: str, **kwargs: Any
    ) -> dict[str, Any]:
        """Account for firmware requests while retaining the captured connection."""
        if self._connection is not connection or not connection.connected:
            raise ICConnectionError("Connection changed before firmware request")
        with _RequestContext(self._metrics):
            return await connection.send_request(command, **kwargs)

    async def verify_firmware_update(self) -> FirmwareUpdateState:
        """Read VER afresh and compare with the explicitly requested target."""
        return await self._firmware.verify()

    def watch_firmware_update(self) -> AsyncIterator[FirmwareUpdateState]:
        """Watch current state and coalesced observations until closed/cancelled.

        Closing the iterator removes only its listener. It sends no device
        command, does not cancel installation, and leaves duplicate protection.
        """
        return self._firmware.watch()

    def set_disconnected_callback(
        self, callback: Callable[[ICBaseController, Exception | None], None] | None
    ) -> None:
        """Set callback for disconnection events."""
        self._disconnected_callback = callback

    async def start(self) -> None:
        """Connect and retrieve system information.

        Startup is transactional: if anything fails after the connection is
        created, the connection is closed and cleared before the error
        propagates, so a failed ``start()`` never leaks a live socket or its
        keepalive task.

        Raises:
            ICConnectionError: If connection fails
            ICCommandError: If system info request fails
            ICResponseError: If the system info response is malformed
        """
        # Tear down any previous connection before replacing it: overwriting
        # the reference leaks the old socket and its keepalive task, and a late
        # disconnect event from it would masquerade as the live connection's.
        if self._connection:
            with contextlib.suppress(Exception):
                await self._connection.disconnect()
            self._connection = None

        # Create connection. notification_batching is forwarded whenever
        # ICConnection accepts it (PR #84); the signature check keeps this
        # branch working - and its full test suite passing - until #84 merges,
        # after which the flag is always forwarded.
        connection_kwargs: dict[str, Any] = {
            "keepalive_interval": self._keepalive_interval,
            "transport": self._transport,
        }
        if "notification_batching" in inspect.signature(ICConnection.__init__).parameters:
            connection_kwargs["notification_batching"] = self._notification_batching
        connection = ICConnection(self._host, self._port, **connection_kwargs)

        # Set disconnect callback. The identity check ignores events from a
        # connection this controller has since replaced - a stale socket dying
        # must not tear down (or trigger reconnection of) the live one.
        def _on_connection_disconnect(exc: Exception | None) -> None:
            if self._connection is connection:
                self._on_disconnect(exc)
            else:
                _LOGGER.debug("Ignoring disconnect from a replaced connection")

        connection.set_disconnect_callback(_on_connection_disconnect)
        self._connection = connection
        self._firmware.attach(connection)

        completed = False
        try:
            # Connect
            await connection.connect()
            self._metrics.successful_connects += 1

            _LOGGER.debug("Connected to IC at %s:%s", self._host, self._port)

            # Fetch system info
            firmware_revision = self._firmware.revision
            with _RequestContext(self._metrics):
                try:
                    response = await connection.send_request(
                        "GetParamList",
                        condition=f"{OBJTYP_ATTR}={SYSTEM_TYPE}",
                        objectList=[{"objnam": "INCR", "keys": ICSystemInfo.ATTRIBUTES_LIST}],
                    )
                except ICResponseError as err:
                    raise ICCommandError(err.code) from err
                try:
                    info = response["objectList"][0]
                    self._system_info = ICSystemInfo(info["objnam"], info["params"])
                    self._firmware.observe_entries([info], snapshot_revision=firmware_revision)
                except (KeyError, IndexError, TypeError) as err:
                    raise ICResponseError(
                        "MALFORMED", "unusable system info response (payload omitted)"
                    ) from err
            completed = True
        finally:
            if not completed:
                # Partial init (connect/system-info failure or cancellation):
                # close the socket so nothing keeps running behind the error.
                with contextlib.suppress(Exception):
                    await connection.disconnect()
                if self._connection is connection:
                    self._firmware.disconnected()
                    self._connection = None

    async def stop(self) -> None:
        """Stop the controller and disconnect.

        The connection reference is detached *before* awaiting the (possibly
        slow) disconnect, so a concurrent ``start()`` creating a replacement
        connection can never be disowned when this coroutine resumes.
        """
        connection, self._connection = self._connection, None
        self._firmware.disconnected(stopped=True)
        if connection:
            await connection.disconnect()

    def _on_disconnect(self, exc: Exception | None) -> None:
        """Handle disconnection from connection layer."""
        self._firmware.disconnected()
        if self._disconnected_callback:
            self._disconnected_callback(self, exc)

    async def send_cmd(
        self,
        cmd: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Send a command and return the response.

        Args:
            cmd: Command name (e.g., "GetParamList")
            extra: Additional parameters

        Returns:
            Response dictionary

        Mutation boundary:
            Case-insensitive ``SetParamList`` is the controller's supported
            object-writer command. Once Color Sync marks its mutation lifecycle
            pending, later same-controller object writes fail immediately and
            must be retried deliberately; they are never queued for replay after
            Sync. Read-only commands continue. Undocumented vendor writers and a
            separately constructed raw ``ICConnection`` are outside this
            controller boundary.

        Raises:
            ICConnectionError: If not connected
            ICCommandError: If command fails
        """
        is_object_writer = cmd.casefold() == "setparamlist"
        if is_object_writer and self._light_group_mutation_pending:
            raise ICError("Color Sync mutation lifecycle is in progress")

        async def _send_on_current_connection() -> dict[str, Any]:
            connection = self._connection
            if connection is None or not connection.connected:
                raise ICConnectionError("Not connected")

            with _RequestContext(self._metrics):
                try:
                    return await connection.send_request(cmd, **(extra or {}))
                except ICResponseError as err:
                    raise ICCommandError(err.code) from err

        if not is_object_writer:
            return await _send_on_current_connection()

        async with self._mutation_lifecycle():
            return await _send_on_current_connection()

    def _mutation_lifecycle(self) -> AbstractAsyncContextManager[None]:
        """Serialize an ordinary object writer and record its owning task."""

        @contextlib.asynccontextmanager
        async def _lifecycle() -> AsyncIterator[None]:
            await self._mutation_lock.acquire()
            self._mutation_owner = asyncio.current_task()
            try:
                yield
            finally:
                self._mutation_owner = None
                self._mutation_lock.release()

        return _lifecycle()

    def _light_group_mutation_lifecycle(self) -> AbstractAsyncContextManager[object]:
        """Own the exclusive Color Sync lifecycle and yield its opaque lease."""

        @contextlib.asynccontextmanager
        async def _lifecycle() -> AsyncIterator[object]:
            if self._light_group_mutation_pending:
                raise ICError("Color Sync mutation lifecycle is in progress")

            # No await may occur between admission and this mark: later public and
            # coalesced writers must observe the lifecycle immediately.
            self._light_group_mutation_pending = True
            acquired = False
            try:
                await self._mutation_lock.acquire()
                acquired = True
                self._mutation_owner = asyncio.current_task()
                lease = object()
                self._light_group_mutation_lease = lease
                yield lease
            finally:
                if acquired:
                    # Callers must cancel and await delegated children before
                    # leaving this context. Invalidate authorization before
                    # releasing the lifecycle to a later writer.
                    self._light_group_mutation_lease = None
                    self._mutation_owner = None
                    self._mutation_lock.release()
                self._light_group_mutation_pending = False

        return _lifecycle()

    async def _send_cmd_on_connection_unlocked(
        self,
        connection: ICConnection,
        cmd: str,
        extra: dict[str, Any] | None = None,
        *,
        _mutation_lease: object,
        request_timeout: float | None = None,
        _before_write_callback: Callable[[int, float], None] | None = None,
        _after_write_callback: Callable[[int], None] | None = None,
    ) -> dict[str, Any]:
        """Send on the captured connection under the active opaque Sync lease."""
        if (
            not self._light_group_mutation_pending
            or not self._mutation_lock.locked()
            or self._mutation_owner is None
            or self._light_group_mutation_lease is None
            or self._light_group_mutation_lease is not _mutation_lease
        ):
            raise ICError("Invalid or inactive Color Sync mutation lease")
        if self._connection is not connection or not connection.connected:
            raise ICConnectionError("Connection changed or is not connected")

        with _RequestContext(self._metrics):
            try:
                return await connection.send_request(
                    cmd,
                    request_timeout=request_timeout,
                    _before_write_callback=_before_write_callback,
                    _after_write_callback=_after_write_callback,
                    **(extra or {}),
                )
            except ICResponseError as err:
                raise ICCommandError(err.code) from err

    async def request_changes(
        self,
        objnam: str,
        changes: dict[str, Any],
    ) -> dict[str, Any]:
        """Submit changes for an object.

        Args:
            objnam: Object name to modify
            changes: Attribute changes to apply

        Returns:
            Response dictionary
        """
        return await self.send_cmd(
            "SETPARAMLIST",
            {"objectList": [{"objnam": objnam, "params": changes}]},
        )

    async def get_all_objects(self, attribute_list: list[str]) -> list[ObjectEntry]:
        """Fetch attributes for all objects.

        Args:
            attribute_list: Attributes to fetch

        Returns:
            List of objects with their attributes
        """
        result = await self.send_cmd(
            "GetParamList",
            {"condition": "", "objectList": [{"objnam": "INCR", "keys": attribute_list}]},
        )
        pruned: list[ObjectEntry] = prune(result["objectList"])
        return pruned

    async def get_query(self, query_name: str, arguments: str = "") -> list[dict[str, Any]]:
        """Execute a query.

        Args:
            query_name: Query name
            arguments: Optional arguments

        Returns:
            Query results
        """
        result = await self.send_cmd("GetQuery", {"queryName": query_name, "arguments": arguments})
        answer: list[dict[str, Any]] = result["answer"]
        return answer

    async def get_configuration(self) -> list[dict[str, Any]]:
        """Get system configuration with bodies and circuits.

        This matches node-intellicenter's GetQuery with queryName="GetConfiguration".

        Returns:
            List of configuration objects including bodies and circuits
        """
        return await self.get_query("GetConfiguration")

    async def get_hardware_definition(self) -> list[dict[str, Any]]:
        """Get complete hardware definition with full object hierarchy.

        Returns the entire panel configuration including all objects in a
        hierarchical structure. Each object includes type, subtype, and
        relationships to other objects.

        This is more comprehensive than get_configuration() and includes
        all equipment types: bodies, circuits, pumps, heaters, chemistry
        controllers, valves, sensors, schedules, remotes, and modules.

        Returns:
            List of hardware definition objects with full hierarchy
        """
        return await self.get_query("GetHardwareDefinition")


class ICModelController(
    _ChemistryMixin,
    _SensorMixin,
    _CoverMixin,
    _ScheduleMixin,
    _CircuitGroupMixin,
    _LightMixin,
    _PumpMixin,
    _BodyMixin,
    _SystemMixin,
    _HeaterMixin,
    ICBaseController,
):
    """Controller that maintains a PoolModel of equipment state."""

    def __init__(
        self,
        host: str,
        model: PoolModel,
        port: int | None = None,
        keepalive_interval: float | None = None,
        transport: TransportType = "tcp",
        notification_batching: bool = True,
        *,
        telemetry_reconcile_interval: float | None = 60.0,
    ) -> None:
        """Initialize the controller.

        Args:
            host: IP address or hostname of IntelliCenter
            model: PoolModel to populate and update
            port: Port number (default: 6681 for TCP, 6680 for WebSocket)
            keepalive_interval: Seconds between keepalive requests
            transport: Transport type - "tcp" or "websocket" (default: "tcp")
            notification_batching: Forwarded to ``ICConnection``. ``True``
                (default) batches NotifyList notifications; pass ``False`` to
                opt back into per-frame delivery.
            telemetry_reconcile_interval: Authoritative telemetry read interval,
                30-900 seconds (default 60). ``None`` disables reconciliation.
        """
        if telemetry_reconcile_interval is not None and (
            not math.isfinite(telemetry_reconcile_interval)
            or not 30 <= telemetry_reconcile_interval <= 900
        ):
            raise ValueError("telemetry_reconcile_interval must be finite and within [30, 900]")
        super().__init__(host, port, keepalive_interval, transport, notification_batching)
        self._model = model
        self._receipt_generation = 0
        self._receipt_connection: ICConnection | None = None
        self._field_receipts: dict[str, dict[str, float]] = {}
        self._receipt_objects: dict[str, PoolObject] = {}
        self._updated_callback: (
            Callable[[ICModelController, Mapping[str, dict[str, Any] | None]], None] | None
        ) = None

        # Per-object subscriptions: key is an objnam (or None for all-object
        # subscribers), value is the list of listeners for that key.
        self._subscriptions: dict[
            str | None,
            list[Callable[[ICModelController, Mapping[str, dict[str, Any] | None]], None]],
        ] = {}

        # Request coalescing state
        # When multiple convenience method calls happen while a request is in-flight,
        # they are merged into a single batch request. Latest value wins for same (objnam, attr).
        self._pending_changes: dict[str, dict[str, str]] = {}  # objnam -> {attr: value}
        self._pending_requests: list[_PendingRequest] = []
        self._coalesce_lock = asyncio.Lock()

        # Runtime-added objects whose RequestParamList subscription has not
        # been acknowledged yet, drained with backoff by a single worker task
        # (the reference keeps it from being garbage-collected). Spawning is
        # paused while start()/stop() tear the worker down so nothing can
        # escape that teardown; start() resumes it once its full subscription
        # is in place.
        self._pending_monitor: set[str] = set()
        self._monitor_task: asyncio.Task[None] | None = None
        self._monitor_paused = False
        self._telemetry_reconcile_interval = telemetry_reconcile_interval
        self._telemetry_task: asyncio.Task[None] | None = None
        self._telemetry_lock = asyncio.Lock()
        self._telemetry_initialized = False
        self._telemetry_cursor: tuple[int, str] | None = None
        self._telemetry_inflight: set[tuple[str, str]] = set()
        self._telemetry_dirty: set[tuple[str, str]] = set()

    def __repr__(self) -> str:
        return (
            f"ICModelController(host={self._host!r}, port={self._port}, "
            f"transport={self._transport!r}, connected={self.connected}, "
            f"objects={self._model.num_objects})"
        )

    @property
    def model(self) -> PoolModel:
        """Return the model."""
        return self._model

    def field_receipt(self, objnam: str, attribute: str) -> dict[str, Any] | None:
        """Describe local receipt of a modeled field, independently of its value.

        Age measures time since ingestion, not panel sampling time. It proves
        neither validity, snapshot completeness, nor physical action. Direct
        model edits and command acknowledgements do not create receipts.
        Missing receipts (including fields omitted after reconnect) return None.
        Unchanged received values refresh receipts without firing subscriptions.
        """
        if self._model[objnam] is not self._receipt_objects.get(objnam):
            return None
        received = self._field_receipts.get(objnam, {}).get(attribute)
        if received is None:
            return None
        return {
            "age_seconds": max(0.0, time.monotonic() - received),
            "connection_generation": self._receipt_generation,
            "current_connection": (
                self._receipt_connection is not None
                and self._receipt_connection is self._connection
                and self.connected
            ),
        }

    def _record_field_receipts(self, entries: list[ObjectEntry]) -> None:
        """Record only fields actually ingested for accepted model objects."""
        received = time.monotonic()
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            objnam, params = entry.get("objnam"), entry.get("params")
            if not isinstance(objnam, str) or not isinstance(params, dict):
                continue
            if objnam in self._model:
                obj = self._model[objnam]
                assert obj is not None
                if self._receipt_objects.get(objnam) is not obj:
                    self._field_receipts.pop(objnam, None)
                    self._receipt_objects[objnam] = obj
                receipts = self._field_receipts.setdefault(objnam, {})
                receipts.update(dict.fromkeys(params, received))

    def set_updated_callback(
        self,
        callback: Callable[[ICModelController, Mapping[str, dict[str, Any] | None]], None] | None,
    ) -> None:
        """Set callback for model updates.

        The callback receives a mapping of objnam to its changed attributes.
        A value of ``None`` marks a *removal*: the object was pruned from the
        model because it disappeared from the authoritative snapshot fetched
        on (re)connect (equipment deleted at the panel). Consumers should tear
        down anything (e.g. Home Assistant entities) they created for that
        objnam. Attribute-change entries are always non-``None`` dicts.

        The payload is shared with per-object subscribers (see
        :meth:`subscribe`) and must be treated as read-only: mutating it would
        be visible to every other listener.
        """
        self._updated_callback = callback

    def subscribe(
        self,
        objnam: str | None,
        callback: Callable[[ICModelController, Mapping[str, dict[str, Any] | None]], None],
    ) -> Callable[[], None]:
        """Subscribe to model updates for one object, or for all objects.

        Unlike :meth:`set_updated_callback` (a single overwrite-slot, typically
        claimed by :class:`ICConnectionHandler`), any number of subscribers can
        be registered, each scoped to a single objnam or to every object.

        Args:
            objnam: Object name to listen for, or ``None`` to receive updates
                for all objects.
            callback: Called as ``callback(controller, changes)``. A per-objnam
                subscriber receives only its object's entry, still as a mapping
                (``{objnam: attrs}``); a ``None``-objnam subscriber receives the
                full update mapping. As with the updated callback, an entry
                value of ``None`` marks the object's *removal* from the model
                (equipment deleted at the panel); attribute-change entries are
                always non-``None`` dicts. Payloads (including the attribute
                dicts) are shared between the legacy callback and all
                subscribers and must be treated as read-only - never mutate
                them; copy first if you need to modify.

        Returns:
            A zero-argument callable that removes this subscription. Calling it
            more than once is safe, as is calling it from within a callback
            during dispatch.

        Note:
            Subscribers are invoked after the legacy updated callback, in
            registration order (all-object subscribers first). A subscriber
            raising is logged and never affects other subscribers, the legacy
            callback, or update processing.
        """
        listeners = self._subscriptions.setdefault(objnam, [])
        listeners.append(callback)
        removed = False

        def _unsubscribe() -> None:
            nonlocal removed
            if removed:
                # Idempotent: a second call must not remove another
                # subscription that registered the same callback object.
                return
            removed = True
            current = self._subscriptions.get(objnam)
            if current is None:
                return
            # Remove by identity, not equality: two distinct listeners that
            # happen to compare equal must not remove each other's entry
            # (mirrors ICConnection.add_notification_observer's remover).
            for index, candidate in enumerate(current):
                if candidate is callback:
                    del current[index]
                    break
            if not current:
                del self._subscriptions[objnam]

        return _unsubscribe

    async def start(self) -> None:
        """Connect, fetch objects, and start monitoring.

        The GetParamList object snapshot fetched here is authoritative: the
        model is reconciled against it, so equipment deleted at the panel is
        pruned from the model (and from the subscription queries built below)
        on every connect and reconnect. Removals are logged at INFO and
        reported to the updated callback as ``{objnam: None}`` entries.

        Startup is transactional: if anything fails after the connection is
        established (object fetch, model load, monitoring subscription), the
        controller is stopped - monitor tasks cancelled and the connection
        closed - before the error propagates.

        Raises:
            ICConnectionError: If connection fails
            ICCommandError: If initialization fails
        """
        # A (re)connect is the generation boundary for runtime subscriptions:
        # the full subscription built below covers every object in the model,
        # so whatever the drain worker still owed the previous connection is
        # superseded. Tear it down before the connection is replaced, and keep
        # spawning paused until that subscription is in place so a NotifyList
        # arriving mid-start() cannot race it with a duplicate request.
        self._monitor_paused = True
        self._telemetry_initialized = False
        await self._cancel_telemetry_task()
        await self._cancel_monitor_task()

        self._receipt_generation += 1
        self._receipt_connection = None
        self._field_receipts.clear()
        self._receipt_objects.clear()
        await super().start()
        # Old transport callbacks may run while base startup closes that socket.
        # Discard their receipts before installing the new notification callback.
        self._field_receipts.clear()
        self._receipt_objects.clear()
        self._receipt_connection = self._connection

        completed = False
        try:
            # Set notification callback
            if self._connection:
                self._connection.set_notification_callback(self._on_notification)

            # Fetch the authoritative snapshot of all objects
            all_objects = await self.get_all_objects(
                [OBJTYP_ATTR, SUBTYP_ATTR, SNAME_ATTR, PARENT_ATTR]
            )

            # Reconcile BEFORE loading and building subscription queries:
            # equipment deleted at the panel never appears in a NotifyList
            # again, so this snapshot is the only signal that an object is
            # gone. Pruning first keeps ghosts out of the tracking queries.
            removed = self._model.reconcile(all_objects)
            ingested = self._model.add_objects(all_objects)
            self._record_field_receipts(all_objects)

            # Partial-snapshot visibility comes from the ingest result:
            # add_objects() returns the ingested objnams and itself emits one
            # WARNING for malformed entries, while expected skips (missing or
            # untracked OBJTYP, e.g. the firmware 3.008+ pruned-params
            # artifacts like _FDR) deliberately stay DEBUG-only. The
            # controller reports the counts at INFO rather than duplicating
            # or escalating the model's diagnostics.
            _LOGGER.info(
                "Model contains %d objects (%d of %d snapshot entries ingested)",
                self._model.num_objects,
                len(ingested),
                len(all_objects),
            )

            if removed:
                _LOGGER.info(
                    "Removed %d object(s) no longer present on the panel: %s",
                    len(removed),
                    ", ".join(removed),
                )
                # Report removals through the updated callback using the
                # documented {objnam: None} convention so consumers can tear
                # down entities for deleted equipment.
                removal_changes: dict[str, dict[str, Any] | None] = dict.fromkeys(removed)
                self._notify_updated(removal_changes)

            # Request monitoring of attributes in batches. Everything in the
            # model at this point (runtime additions included) is covered by
            # these queries; only objects added after this stay pending.
            self._pending_monitor.clear()
            attributes = self._model.attributes_to_track()
            query: list[dict[str, Any]] = []
            num_attributes = 0

            for items in attributes:
                keys_len = len(items["keys"])
                # Flush before the batch would exceed the limit (a single
                # object with more keys than the limit is still sent alone).
                if query and num_attributes + keys_len > MAX_ATTRIBUTES_PER_QUERY:
                    firmware_revision = self._firmware.revision
                    res = await self.send_cmd("RequestParamList", {"objectList": query})
                    self._firmware.observe_entries(
                        res["objectList"], snapshot_revision=firmware_revision
                    )
                    self._apply_updates(res["objectList"])
                    query = []
                    num_attributes = 0
                query.append(items)
                num_attributes += keys_len

            # Send remaining
            if query:
                firmware_revision = self._firmware.revision
                res = await self.send_cmd("RequestParamList", {"objectList": query})
                self._firmware.observe_entries(
                    res["objectList"], snapshot_revision=firmware_revision
                )
                self._apply_updates(res["objectList"])

            # Resume the drain worker for anything added while the queries
            # above were being built and sent.
            self._monitor_paused = False
            if self._pending_monitor:
                self._ensure_monitor_worker()
            self._telemetry_initialized = True
            self._telemetry_cursor = None
            if self._telemetry_reconcile_interval is not None:
                self._telemetry_task = asyncio.create_task(
                    self._telemetry_worker(), name="intellicenter-telemetry-reconcile"
                )
                self._telemetry_task.add_done_callback(self._on_telemetry_task_done)
            completed = True
        finally:
            if not completed:
                # Partial init: tear everything down so the failure cannot
                # leak a live connection or background tasks.
                with contextlib.suppress(Exception):
                    await self.stop()

    async def stop(self) -> None:
        """Stop the controller: cancel the monitor worker, then disconnect."""
        self._monitor_paused = True
        self._telemetry_initialized = False
        await self._cancel_telemetry_task()
        await self._cancel_monitor_task()
        await super().stop()

    async def _cancel_telemetry_task(self) -> None:
        task = self._telemetry_task
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def _on_telemetry_task_done(self, task: asyncio.Task[None]) -> None:
        if self._telemetry_task is task:
            self._telemetry_task = None
        if not task.cancelled() and (exc := task.exception()) is not None:
            _LOGGER.warning("Telemetry reconciliation worker stopped: %s", exc)

    @property
    def telemetry_reconciliation_running(self) -> bool:
        """Return whether the periodic telemetry worker is running."""
        task = self._telemetry_task
        return task is not None and not task.done()

    async def reconcile_now(self) -> None:
        """Run one telemetry batch, even when periodic reads are disabled.

        Manual and scheduled calls share a cursor and run serially. Skip calls
        outside an initialized connection or queued across a restart. Read
        failures propagate to the caller without changing the worker's timer.
        """
        if not self._telemetry_initialized or not self.connected:
            return
        generation = self._receipt_generation
        async with self._telemetry_lock:
            if self._receipt_generation == generation:
                await self._reconcile_telemetry()

    async def _telemetry_worker(self) -> None:
        interval = self._telemetry_reconcile_interval
        assert interval is not None
        delay = interval
        deadline = time.monotonic() + delay
        failed = False
        unexpected_logged = False
        while self._telemetry_initialized:
            await asyncio.sleep(max(0.0, deadline - time.monotonic()))
            try:
                await self.reconcile_now()
            except Exception as err:
                if not isinstance(err, ICTimeoutError) or err.delivery_uncertain:
                    delay = min(delay * 2, 900.0)
                if not unexpected_logged and not isinstance(
                    err, (ICError, OSError, ValueError, TypeError, KeyError)
                ):
                    _LOGGER.exception(
                        "Unexpected error reconciling telemetry; next read in %.0fs", delay
                    )
                    unexpected_logged = True
                else:
                    _LOGGER.log(
                        logging.DEBUG if failed else logging.WARNING,
                        "Telemetry reconciliation failed: %s; next read in %.0fs",
                        err,
                        delay,
                    )
                failed = True
                deadline = time.monotonic() + delay
            else:
                if failed:
                    _LOGGER.debug("Telemetry reconciliation recovered")
                failed = False
                unexpected_logged = False
                delay = interval
                deadline += delay
            now = time.monotonic()
            if deadline <= now:
                deadline += (math.floor((now - deadline) / delay) + 1) * delay

    async def _reconcile_telemetry(self) -> None:
        connection = self._connection
        generation = self._receipt_generation
        if connection is None or not self.connected or not self._telemetry_initialized:
            return
        targets: list[dict[str, Any]] = []
        for entry in self._model.attributes_to_track():
            obj = self._model[entry["objnam"]]
            if obj is None:
                continue
            keys: set[str] = set()
            if obj.objtype == "SENSE":
                keys = {"SOURCE", "PROBE"}
            elif obj.objtype == "BODY":
                keys = {"TEMP", "LSTTMP"}
            elif obj.objtype == "CHEM" and obj.subtype == "ICHLOR":
                keys = {"SALT"}
            keys.intersection_update(entry["keys"])
            if keys:
                targets.append({"objnam": obj.objnam, "keys": sorted(keys)})
        # Two-key objects first keep every nonfinal batch full, preserving
        # ceil(keys / 50) ticks without splitting an object's telemetry.
        targets.sort(key=lambda entry: (-len(entry["keys"]), entry["objnam"]))
        if not targets:
            self._telemetry_cursor = None
            return
        # A single-batch inventory must never inherit an incomplete rotation.
        if sum(len(entry["keys"]) for entry in targets) <= MAX_ATTRIBUTES_PER_QUERY:
            self._telemetry_cursor = None
        cursor = (
            bisect_right(
                targets,
                self._telemetry_cursor,
                key=lambda entry: (-len(entry["keys"]), entry["objnam"]),
            )
            if self._telemetry_cursor is not None
            else 0
        )
        if cursor == len(targets):
            cursor = 0
        query: list[dict[str, Any]] = []
        count = 0
        for entry in targets[cursor:]:
            if count + len(entry["keys"]) > MAX_ATTRIBUTES_PER_QUERY:
                break
            query.append(entry)
            count += len(entry["keys"])
        objects = {entry["objnam"]: self._model[entry["objnam"]] for entry in query}
        requested = {(entry["objnam"], key) for entry in query for key in entry["keys"]}
        self._telemetry_inflight = requested
        self._telemetry_dirty = set()
        try:
            response = await self.send_cmd("GetParamList", {"objectList": query})
            if (
                self._connection is not connection
                or not self.connected
                or not self._telemetry_initialized
                or self._receipt_generation != generation
            ):
                return
            entries = response.get("objectList")
            if not isinstance(entries, list):
                raise ICResponseError("MALFORMED", "unusable telemetry response (payload omitted)")
            filtered: dict[str, dict[str, Any]] = {}
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                objnam, params = entry.get("objnam"), entry.get("params")
                if not isinstance(objnam, str) or not isinstance(params, dict):
                    continue
                if objnam not in objects or self._model[objnam] is not objects[objnam]:
                    continue
                for key, value in params.items():
                    pair = (objnam, key)
                    if pair in requested and pair not in self._telemetry_dirty:
                        filtered.setdefault(objnam, {})[key] = value
            self._apply_updates(
                [{"objnam": objnam, "params": params} for objnam, params in filtered.items()]
            )
            last = query[-1]
            self._telemetry_cursor = (
                None
                if cursor + len(query) == len(targets)
                else (-len(last["keys"]), last["objnam"])
            )
        finally:
            self._telemetry_inflight = set()
            self._telemetry_dirty = set()

    async def _cancel_monitor_task(self) -> None:
        """Cancel and await the drain worker, if one is running."""
        task = self._monitor_task
        if task is None:
            return
        task.cancel()
        # Wait for cancellation so the task is never destroyed pending.
        await asyncio.gather(task, return_exceptions=True)

    def _on_notification(self, msg: dict[str, Any]) -> None:
        """Handle NotifyList notifications."""
        if msg.get("command") == "NotifyList":
            try:
                self._apply_updates(msg["objectList"])
            except (KeyError, TypeError, ValueError) as err:
                _LOGGER.exception("Error processing NotifyList: %s", err)

    def _apply_updates(self, changes_as_list: list[ObjectEntry]) -> dict[str, dict[str, Any]]:
        """Apply updates to the model.

        A NotifyList may introduce a brand-new object (e.g. equipment installed
        while the connection is live). process_updates() adds such objects to the
        model and reports their objnams via ``added_objnams``; they are then
        queued for a RequestParamList so IntelliCenter starts pushing their
        monitored attributes (a newly-added object is not monitored otherwise).
        """
        if self._telemetry_inflight:
            for entry in changes_as_list:
                if (
                    isinstance(entry, dict)
                    and isinstance(entry.get("objnam"), str)
                    and isinstance(entry.get("params"), dict)
                ):
                    self._telemetry_dirty.update(
                        (entry["objnam"], key)
                        for key in entry["params"]
                        if (entry["objnam"], key) in self._telemetry_inflight
                    )
        added_objnams: set[str] = set()
        updates = self._model.process_updates(changes_as_list, added_objnams)
        self._record_field_receipts(changes_as_list)

        # Update ICSystemInfo if changed
        if self._system_info and self._system_info.objnam in updates:
            self._system_info.update(updates[self._system_info.objnam])

        # Queue monitoring for any newly-added objects. The pending set and its
        # drain worker retry transient failures: the object is already in the
        # model, so no later notification would ever re-report it as added.
        # Queued *before* the user callback so a callback raise cannot abort
        # monitoring of new equipment.
        if added_objnams:
            self._pending_monitor |= added_objnams
            self._ensure_monitor_worker()

        # Notify callback (newly-added objects are included in updates, so the
        # existing callback path surfaces them to consumers).
        self._notify_updated(updates)

        return updates

    def _notify_updated(self, updates: Mapping[str, dict[str, Any] | None]) -> None:
        """Invoke the consumer updated callback, containing any exception.

        A consumer callback raising must never break update processing,
        monitoring, startup or the reconnect machinery that dispatches
        updates. An entry with value ``None`` marks an object removed from
        the model (reconnect reconciliation); attribute changes are dicts.

        Per-object subscribers (see :meth:`subscribe`) are dispatched from the
        same place, after the legacy callback, so ordering and semantics are
        identical for both mechanisms.
        """
        if not updates:
            return
        if self._updated_callback:
            try:
                self._updated_callback(self, updates)
            except Exception:
                _LOGGER.exception("Error in model updated callback")
        self._dispatch_subscriptions(updates)

    def _dispatch_subscriptions(self, updates: Mapping[str, dict[str, Any] | None]) -> None:
        """Fan updates out to per-object and all-object subscribers.

        Each invocation is exception-guarded so one subscriber raising cannot
        affect other subscribers or the reader path. The all-object list AND
        every applicable per-object list are snapshotted up front, before any
        callback is invoked, so subscribing or unsubscribing from within a
        callback (its own key or any other) only affects *future* dispatches -
        never the one in flight.
        """
        if not self._subscriptions:
            return

        # (callback, payload, objnam-or-None-for-all) triples, captured before
        # any callback runs.
        dispatch: list[
            tuple[
                Callable[[ICModelController, Mapping[str, dict[str, Any] | None]], None],
                Mapping[str, dict[str, Any] | None],
                str | None,
            ]
        ] = [(callback, updates, None) for callback in self._subscriptions.get(None, ())]

        for objnam, changes in updates.items():
            listeners = self._subscriptions.get(objnam)
            if not listeners:
                continue
            entry: Mapping[str, dict[str, Any] | None] = {objnam: changes}
            dispatch.extend((callback, entry, objnam) for callback in listeners)

        for callback, payload, scope in dispatch:
            try:
                callback(self, payload)
            except Exception:
                if scope is None:
                    _LOGGER.exception("Error in model update subscriber (all objects)")
                else:
                    _LOGGER.exception("Error in model update subscriber for %s", scope)

    def _on_monitor_task_done(self, task: asyncio.Task[None]) -> None:
        """Discard a finished monitor task and surface any unexpected error.

        Expected connection errors are handled inside the task; this catches
        anything else (a bug, or a callback raising) so it is logged rather than
        silently swallowed by asyncio.
        """
        if self._monitor_task is task:
            self._monitor_task = None
        if not task.cancelled():
            exc = task.exception()
            if exc is not None:
                _LOGGER.warning("Monitor request for new objects failed: %s", exc)

    def _monitor_queries_for(self, objnams: set[str]) -> list[dict[str, Any]]:
        """Build per-object {objnam, keys} tracking queries for the given objects.

        Equivalent to filtering ``PoolModel.attributes_to_track()`` down to
        ``objnams``, but built directly from the model's attribute map so the
        cost scales with the number of new objects instead of the size of the
        whole model. Objects the model does not hold (or does not track) are
        skipped.
        """
        # The model only ever holds objects whose type is in its attribute map,
        # so the per-type lookup below cannot miss for a held object. The map
        # has no public accessor; this mirrors attributes_to_track() exactly.
        attribute_map = self._model._attribute_map
        queries: list[dict[str, Any]] = []
        for objnam in sorted(objnams):
            pool_obj = self._model[objnam]
            if pool_obj is None:
                continue
            attributes = attribute_map.get(pool_obj.objtype)
            if attributes:
                queries.append({"objnam": pool_obj.objnam, "keys": list(attributes)})
        return queries

    def _ensure_monitor_worker(self) -> None:
        """Start the pending-monitor drain worker unless one is already running.

        _on_notification is a synchronous callback, so the network work runs
        in a background task. While start()/stop() are tearing the worker
        down, or if no event loop is running (e.g. direct synchronous calls in
        tests), the objnams simply stay pending rather than spawning a task
        that would escape the teardown or crash.
        """
        if self._monitor_paused:
            _LOGGER.debug(
                "Controller starting or stopping; deferring monitor request for new objects %s",
                sorted(self._pending_monitor),
            )
            return
        if self._monitor_task is not None and not self._monitor_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            _LOGGER.debug(
                "No running loop; deferring monitor request for new objects %s",
                sorted(self._pending_monitor),
            )
            return
        task = loop.create_task(self._drain_pending_monitor())
        # The reference keeps the task alive; the done callback clears it and
        # logs any unexpected failure.
        self._monitor_task = task
        task.add_done_callback(self._on_monitor_task_done)

    async def _drain_pending_monitor(self) -> None:
        """Subscribe every pending runtime-added object, retrying transient failures.

        At most one instance runs at a time (see _ensure_monitor_worker) and
        each attempt covers everything pending at that moment, so additions
        that arrive while an attempt is in flight or backing off merge into
        the next one. Objects the model no longer holds are dropped before
        each attempt. Failure policy:

        - ICTimeoutError, or a malformed reply (ICResponseError): retry after
          a backoff that doubles from MONITOR_RETRY_BASE_DELAY up to
          MONITOR_RETRY_MAX_DELAY. The attempt count is not capped, only the
          rate; the sleep happens here, never while a request is in flight.
          The first failure is a WARNING, the retries that follow are DEBUG.
        - ICCommandError: the panel rejected the command, so a retry would
          only repeat the rejection. Logged at WARNING and dropped.
        - ICConnectionError / OSError: the link is gone. The worker ends; the
          reconnect's start() rebuilds every subscription from the model.
        - Anything else (a bug, or an error class not listed here): retried
          like a transient failure so the objnams never sit pending with no
          worker to drain them. The first occurrence is an ERROR with its
          traceback, the retries that follow are DEBUG. This first-occurrence
          gate is independent of the transient one, so a bug surfacing partway
          through a timeout outage is still reported at ERROR.
        """
        delay = MONITOR_RETRY_BASE_DELAY
        failures = 0
        unexpected_failures = 0
        while self._pending_monitor:
            gone = {objnam for objnam in self._pending_monitor if objnam not in self._model}
            if gone:
                _LOGGER.debug("Dropping monitor request for removed objects %s", sorted(gone))
                self._pending_monitor -= gone
            objnams = set(self._pending_monitor)
            try:
                await self._request_monitoring_for(objnams)
            except ICCommandError as err:
                _LOGGER.warning(
                    "IntelliCenter rejected monitor request for new objects %s (code %s); "
                    "not retrying",
                    sorted(objnams),
                    err.error_code,
                )
                self._pending_monitor -= objnams
                # The rejection closes this pending set: objnams merged in
                # since (or added later) start with a fresh backoff.
                delay = MONITOR_RETRY_BASE_DELAY
                failures = 0
                unexpected_failures = 0
                continue
            except (ICConnectionError, OSError) as err:
                _LOGGER.warning(
                    "Failed to request monitoring for new objects %s: %s; "
                    "subscriptions are rebuilt on reconnect",
                    sorted(objnams),
                    err,
                )
                return
            except (ICTimeoutError, ICResponseError) as err:
                failures += 1
                _LOGGER.log(
                    logging.WARNING if failures == 1 else logging.DEBUG,
                    "Monitor request for new objects %s failed: %s; retrying in %.0fs",
                    sorted(objnams),
                    err,
                    delay,
                )
            except Exception:
                unexpected_failures += 1
                # Traceback on the first occurrence of an outage only; ruff's
                # blind-except rule needs the literal .exception() call.
                if unexpected_failures == 1:
                    _LOGGER.exception(
                        "Unexpected error requesting monitoring for new objects %s; "
                        "retrying in %.0fs",
                        sorted(objnams),
                        delay,
                    )
                else:
                    _LOGGER.debug(
                        "Unexpected error requesting monitoring for new objects %s; "
                        "retrying in %.0fs",
                        sorted(objnams),
                        delay,
                    )
            else:
                self._pending_monitor -= objnams
                delay = MONITOR_RETRY_BASE_DELAY
                failures = 0
                unexpected_failures = 0
                continue
            await asyncio.sleep(delay)
            delay = min(delay * 2, MONITOR_RETRY_MAX_DELAY)

    async def _request_monitoring_for(self, objnams: set[str]) -> None:
        """Request attribute monitoring for the given (newly-added) objects.

        Builds the same per-object {objnam, keys} query that start() uses, from
        the model's attribute map, and sends it in batches bounded by
        MAX_ATTRIBUTES_PER_QUERY. Errors propagate to the caller (the drain
        worker), which decides whether they are retryable.
        """
        # Build tracking queries for only the new objects so we only
        # (re-)subscribe what is needed.
        queries = self._monitor_queries_for(objnams)
        if not queries:
            return

        batch: list[dict[str, Any]] = []
        num_attributes = 0
        for items in queries:
            keys_len = len(items["keys"])
            # Flush the current batch before it would exceed the limit (a
            # single object with more keys than the limit is still sent alone).
            if batch and num_attributes + keys_len > MAX_ATTRIBUTES_PER_QUERY:
                await self._send_monitor_batch(batch)
                batch = []
                num_attributes = 0
            batch.append(items)
            num_attributes += keys_len

        if batch:
            await self._send_monitor_batch(batch)

    async def _send_monitor_batch(self, batch: list[dict[str, Any]]) -> None:
        """Send one RequestParamList batch and apply the response.

        Raises:
            ICResponseError: If the reply carries no usable ``objectList``. The
                subscription cannot be taken as acknowledged, so the caller
                treats this as a retryable failure (an empty list is fine).
        """
        firmware_revision = self._firmware.revision
        res = await self.send_cmd("RequestParamList", {"objectList": batch})
        object_list = res.get("objectList")
        if not isinstance(object_list, list):
            raise ICResponseError(
                "MALFORMED", "RequestParamList returned no usable objectList (payload omitted)"
            )
        self._firmware.observe_entries(object_list, snapshot_revision=firmware_revision)
        self._apply_updates(object_list)

    # --------------------------------------------------------------------------
    # Request coalescing for convenience methods
    # --------------------------------------------------------------------------

    async def _queue_property_change(self, objnam: str, changes: dict[str, str]) -> dict[str, Any]:
        """Queue a property change with automatic coalescing.

        Used by convenience methods (set_*, etc.) to enable smart batching.
        When multiple calls happen while a request is in-flight, they are
        merged into a single batch request:

        - Same (objnam, attr): latest value wins
        - Different attrs on same objnam: merged into one params dict
        - Different objnams: batched into one SETPARAMLIST

        Direct API access via request_changes() bypasses coalescing for
        users who need precise control over request timing.

        Args:
            objnam: Object name to modify
            changes: Attribute changes to apply (already stringified)

        Returns:
            Response dictionary from the batched request
        """
        if self._light_group_mutation_pending:
            raise ICError("Color Sync mutation lifecycle is in progress")

        owned_changes = {objnam: dict(changes)}
        request = _PendingRequest(owned_changes)

        # Merge changes into pending (latest value wins for same objnam+attr)
        if objnam not in self._pending_changes:
            self._pending_changes[objnam] = {}
        self._pending_changes[objnam].update(owned_changes[objnam])

        # Track this request so it gets notified when batch completes
        self._pending_requests.append(request)

        # Try to flush - if lock is held, we wait and our changes get batched
        try:
            await self._flush_pending_changes(request)
            return await request.future
        except asyncio.CancelledError:
            self._remove_pending_request(request)
            raise

    def _rebuild_pending_changes(self) -> None:
        """Rebuild latest-wins aggregation from requests still awaiting detach."""
        rebuilt: dict[str, dict[str, str]] = {}
        for request in self._pending_requests:
            for objnam, attrs in request.changes.items():
                rebuilt.setdefault(objnam, {}).update(attrs)
        self._pending_changes = rebuilt

    def _remove_pending_request(self, request: _PendingRequest) -> None:
        """Remove one not-yet-detached request without leaving a live future."""
        removed = False
        for index, pending in enumerate(self._pending_requests):
            if pending is request:
                self._pending_requests.pop(index)
                removed = True
                break

        if removed:
            self._rebuild_pending_changes()

        if not request.future.done():
            request.future.cancel()
        # Cancellation can arrive after another flush detached this request and
        # completed its future with either a result or an exception. Always
        # retrieve the terminal state so a caller-level CancelledError cannot
        # orphan a completed exception warning.
        with contextlib.suppress(asyncio.CancelledError):
            request.future.exception()

    async def _flush_pending_changes(self, owner_request: _PendingRequest) -> None:
        """Flush all pending changes in a single batch request.

        Only one flush runs at a time. While one is in progress, new requests
        queue up and will be sent in the next batch.
        """
        async with self._coalesce_lock:
            # Another flush may already have detached and completed this
            # caller's request while it waited for the coalescing lock. Such a
            # caller must observe its own future next; it cannot detach or send
            # work admitted by a later caller.
            if not any(request is owner_request for request in self._pending_requests):
                return
            if not self._pending_changes:
                return

            # Atomically capture and clear pending state
            changes = self._pending_changes
            requests = self._pending_requests
            self._pending_changes = {}
            self._pending_requests = []

            # Build batched request
            object_list = [
                {"objnam": objnam, "params": params} for objnam, params in changes.items()
            ]

            _LOGGER.debug(
                "Flushing %d coalesced changes for %d objects",
                sum(len(p) for p in changes.values()),
                len(changes),
            )

            try:
                response = await self.send_cmd("SETPARAMLIST", {"objectList": object_list})
                # Resolve all waiting futures with the same response
                for req in requests:
                    if not req.future.done():
                        req.future.set_result(response)
            except asyncio.CancelledError:
                # The transport may already have accepted this batch. Never
                # requeue or retry it. The cancelled initiating caller keeps its
                # CancelledError; peers receive one stable uncertainty failure.
                if not owner_request.future.done():
                    owner_request.future.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    owner_request.future.exception()
                uncertainty = ICError(
                    "Coalesced mutation delivery is unknown after flush cancellation"
                )
                for req in requests:
                    if req is not owner_request and not req.future.done():
                        req.future.set_exception(uncertainty)
                raise
            except (ICError, OSError) as e:
                # Propagate error to all waiters
                for req in requests:
                    if not req.future.done():
                        req.future.set_exception(e)
            except Exception as e:
                # Unexpected failure: the detached batch can never be re-sent,
                # so the peer futures must still be resolved or their callers
                # hang forever. The owner observes the error via the re-raise
                # (its own future is abandoned unresolved, so no stale
                # "exception never retrieved" warning is left behind).
                _LOGGER.exception("Unexpected error flushing coalesced changes")
                for req in requests:
                    if req is not owner_request and not req.future.done():
                        req.future.set_exception(e)
                raise

    # --------------------------------------------------------------------------
    # Convenience methods for common operations
    # --------------------------------------------------------------------------

    async def set_circuit_state(self, objnam: str, state: bool) -> dict[str, Any]:
        """Set a circuit on or off.

        Args:
            objnam: Object name of the circuit
            state: True for ON, False for OFF

        Returns:
            Response dictionary

        Note:
            This method uses request coalescing. Multiple rapid calls will be
            batched together, with the latest state winning for each circuit.
        """
        return await self._queue_property_change(
            objnam, {STATUS_ATTR: STATUS_ON if state else STATUS_OFF}
        )

    async def set_multiple_circuit_states(self, objnams: list[str], state: bool) -> dict[str, Any]:
        """Set multiple circuits on or off simultaneously.

        This matches node-intellicenter's SetObjectStatus(array, boolean) functionality.

        Args:
            objnams: List of object names to control
            state: True for ON, False for OFF

        Returns:
            Response dictionary

        Note:
            This method uses request coalescing. All circuits are queued together
            and sent in a single batch request.
        """
        status = STATUS_ON if state else STATUS_OFF
        changes = {objnam: {STATUS_ATTR: status} for objnam in objnams}
        return await self._queue_batch_changes(changes)

    async def _queue_batch_changes(self, changes: dict[str, dict[str, str]]) -> dict[str, Any]:
        """Queue multiple object changes with automatic coalescing.

        More efficient than multiple _queue_property_change calls when you have
        multiple changes ready at once - creates only one Future for the batch.

        Args:
            changes: Dict mapping objnam -> {attr: value}

        Returns:
            Response dictionary from the batched request
        """
        if self._light_group_mutation_pending:
            raise ICError("Color Sync mutation lifecycle is in progress")

        owned_changes = {objnam: dict(attrs) for objnam, attrs in changes.items()}
        request = _PendingRequest(owned_changes)

        # Merge all changes into pending
        for objnam, attrs in owned_changes.items():
            if objnam not in self._pending_changes:
                self._pending_changes[objnam] = {}
            self._pending_changes[objnam].update(attrs)

        self._pending_requests.append(request)
        try:
            await self._flush_pending_changes(request)
            return await request.future
        except asyncio.CancelledError:
            self._remove_pending_request(request)
            raise

    def _get_attr_as_int(self, objnam: str, attr: str) -> int | None:
        """Get an attribute value as an integer, or None if unavailable."""
        obj = self._model[objnam]
        if obj and obj[attr]:
            try:
                return int(obj[attr])
            except (ValueError, TypeError):
                return None
        return None

    def _get_attr_as_float(self, objnam: str, attr: str) -> float | None:
        """Get an attribute value as a float, or None if unavailable."""
        obj = self._model[objnam]
        if obj and obj[attr]:
            try:
                return float(obj[attr])
            except (ValueError, TypeError):
                return None
        return None

    # =========================================================================
    # Entity Discovery Helpers (for Home Assistant integration setup)
    # =========================================================================

    def get_all_entities(self) -> dict[str, list[Any]]:
        """Get all entities grouped by type for Home Assistant discovery.

        Returns:
            Dict with keys: bodies, circuits, circuit_groups, lights, color_lights,
            color_light_groups, pumps, heaters, sensors, chem_controllers, schedules, valves
        """
        return {
            "bodies": self.get_bodies(),
            "circuits": [c for c in self.get_circuits() if not c.is_a_light],
            "circuit_groups": self.get_circuit_groups(),
            "lights": self.get_lights(include_shows=False),
            "light_shows": [obj for obj in self._model if obj.is_a_light_show],
            "color_lights": self.get_color_lights(),
            "color_light_groups": self.get_color_light_groups(),
            "pumps": self.get_pumps(),
            "heaters": self.get_heaters(),
            "sensors": self.get_sensors(),
            "chem_controllers": self.get_chem_controllers(),
            "schedules": self.get_schedules(),
            "valves": self.get_valves(),
        }

    def get_featured_entities(self) -> list[PoolObject]:
        """Get entities marked as 'featured' in IntelliCenter.

        These are typically the most important entities that should
        be prominently displayed.

        Returns:
            List of featured PoolObject
        """
        return [obj for obj in self._model if obj.is_featured]


# Reconnection constants
DEFAULT_RECONNECT_DELAY = 30
DEFAULT_DISCONNECT_DEBOUNCE = 15
MAX_RECONNECT_DELAY = 600
CIRCUIT_BREAKER_FAILURES = 5
CIRCUIT_BREAKER_RESET_TIME = 300

# Failure types a connection attempt is expected to raise. Anything else is
# logged with a traceback but still counts as a failed attempt: an unexpected
# exception must not end reconnection permanently.
_EXPECTED_START_ERRORS = (
    ICTimeoutError,
    TimeoutError,
    OSError,
    ICConnectionError,
    ICCommandError,
)


@runtime_checkable
class ICConnectionHandlerCallbacks(Protocol):
    """Protocol for ICConnectionHandler event callbacks.

    Implement this protocol to handle connection lifecycle events.
    """

    def on_started(self, controller: ICBaseController) -> None:
        """Called on initial successful connection."""
        ...

    def on_reconnected(self, controller: ICBaseController) -> None:
        """Called when reconnected after a disconnect."""
        ...

    def on_disconnected(self, controller: ICBaseController, exc: Exception | None) -> None:
        """Called when disconnected (after debounce period)."""
        ...

    def on_retrying(self, delay: int) -> None:
        """Called before each retry attempt."""
        ...

    def on_updated(
        self, controller: ICModelController, updates: Mapping[str, dict[str, Any] | None]
    ) -> None:
        """Called when model is updated (only for ICModelController).

        An entry with value ``None`` marks an object removed from the model
        during reconnect reconciliation (equipment deleted at the panel).
        """
        ...


class ICConnectionHandler:
    """Manages automatic reconnection with exponential backoff.

    This handler wraps a controller and provides automatic reconnection
    with exponential backoff, circuit breaker pattern, and debounced
    disconnect notifications.

    Example:
        model = PoolModel()
        controller = ICModelController("192.168.1.100", model)
        handler = ICConnectionHandler(controller)

        # Override callbacks
        handler.on_started = lambda ctrl: print("Connected!")
        handler.on_disconnected = lambda ctrl, exc: print(f"Disconnected: {exc}")

        await handler.start()
    """

    def __init__(
        self,
        controller: ICBaseController,
        time_between_reconnects: int = DEFAULT_RECONNECT_DELAY,
        disconnect_debounce_time: int = DEFAULT_DISCONNECT_DEBOUNCE,
    ) -> None:
        """Initialize the handler.

        Args:
            controller: Controller to manage
            time_between_reconnects: Initial reconnect delay (seconds)
            disconnect_debounce_time: Grace period before disconnect notification
        """
        self._controller = controller
        self._time_between_reconnects = time_between_reconnects
        self._disconnect_debounce_time = disconnect_debounce_time

        self._starter_task: asyncio.Task[None] | None = None
        self._disconnect_debounce_task: asyncio.Task[None] | None = None
        self._stop_task: asyncio.Task[None] | None = None
        self._start_attempt: asyncio.Future[None] | None = None
        self._stopped = False
        self._first_time = True
        self._is_connected = False

        # Circuit breaker
        self._failure_count = 0
        self._last_failure_time: float | None = None

        # Outage bookkeeping (see ICOutage / last_outage)
        self._outage_started: tuple[datetime, float] | None = None
        self._outage_failures = 0
        self._last_outage: ICOutage | None = None

        # Set callbacks on controller
        controller.set_disconnected_callback(self._on_disconnect)

        if isinstance(controller, ICModelController):
            controller.set_updated_callback(self._on_model_updated)

    def __repr__(self) -> str:
        return (
            f"ICConnectionHandler(controller={self._controller!r}, "
            f"connected={self.connected}, failures={self._failure_count})"
        )

    @property
    def controller(self) -> ICBaseController:
        """Return the managed controller."""
        return self._controller

    @property
    def connected(self) -> bool:
        """Return True while the connection is established (and not stopped).

        Combines the handler's own flag with the controller's live transport
        state, gated on not having been stopped:
        ``not self._stopped and (self._is_connected or self._controller.connected)``.

        The handler flag is only set *after* ``controller.start()`` returns, but
        a (re)connect's initial object snapshot - reconcile removals plus the
        attribute backfill - is dispatched from *within* ``start()``, after the
        socket is up but before that flag is set. Reading the raw flag there
        reported ``False`` during the very fan-out that carries the reconnect's
        fresh state, so a consumer gating availability on ``connected`` (e.g. a
        Home Assistant coordinator) would render every entity momentarily
        unavailable on each reconnect. Or-ing in the live transport state
        (already ``True`` throughout that in-``start()`` dispatch) closes that
        window; on a genuine outage both terms are ``False``.

        The ``not self._stopped`` guard keeps ``stop()`` synchronous: ``stop()``
        sets ``_stopped`` and clears ``_is_connected`` immediately, but the
        controller teardown that closes the socket runs in a background task, so
        without the guard the still-live transport would keep this ``True``
        until that task ran (or indefinitely if ``stop()`` was called with no
        running loop). ``start()`` clears ``_stopped`` again.
        """
        return not self._stopped and (self._is_connected or self._controller.connected)

    @property
    def last_outage(self) -> ICOutage | None:
        """Return the most recent completed outage, or ``None`` if none yet.

        Set immediately before ``on_reconnected`` fires, so the callback can
        read it. The initial connection (``on_started``) is not an outage, and
        an outage still in progress is not reported. ``stop()`` discards an
        in-progress outage but keeps the last completed one.

        This cannot distinguish a panel reboot from a network interruption;
        see :class:`ICOutage`.
        """
        return self._last_outage

    async def start(self) -> None:
        """Start the connection handler.

        This method waits for the first successful connection before returning.
        If the first connection attempt fails, the exception is raised.
        Subsequent reconnections happen automatically in the background.

        Concurrent ``start()`` calls share (and await) the same first attempt.
        After ``stop()``/``astop()`` the handler may be started again; any
        still-running teardown from the previous stop is awaited first so the
        old connection cannot race the new one.

        Raises:
            ICConnectionError: If the first connection attempt fails.
        """
        # Serialize with an in-flight teardown from a previous stop(): the old
        # controller.stop() must fully release its connection before a new one
        # is opened, or the resumed teardown could disown the fresh socket.
        # _finish_stop_task() awaits the teardown's ACTUAL completion - a
        # teardown that was cancelled mid-flight is re-run, never treated as
        # done - so a reconnect can never race a half-closed connection.
        await self._finish_stop_task()
        self._stopped = False

        attempt = self._start_attempt
        if attempt is not None and attempt.done() and self._is_connected:
            # Already connected (e.g. start() called twice): nothing to do.
            return
        if attempt is None:
            attempt = asyncio.get_running_loop().create_future()
            self._start_attempt = attempt
            self._starter_task = asyncio.create_task(self._starter(first_attempt=attempt))
            self._starter_task.add_done_callback(self._on_starter_task_done)

        # Shield the shared attempt: cancelling one concurrent start() caller
        # must not cancel the attempt other callers (and the handler) rely on.
        await asyncio.shield(attempt)

    def stop(self) -> None:
        """Stop the handler and controller.

        Synchronous and safe to call from callbacks. The controller teardown
        runs in a tracked background task; use :meth:`astop` to also wait for
        that teardown to complete (e.g. in Home Assistant's
        ``async_unload_entry``). After stopping, the handler can be started
        again with :meth:`start`.
        """
        self._stopped = True
        self._is_connected = False
        self._outage_started = None
        if self._starter_task:
            self._starter_task.cancel()
            self._starter_task = None
        if self._disconnect_debounce_task:
            self._disconnect_debounce_task.cancel()
            self._disconnect_debounce_task = None
        if self._start_attempt is not None:
            if not self._start_attempt.done():
                self._start_attempt.cancel()
            elif not self._start_attempt.cancelled():
                # Consume any unretrieved failure so dropping the reference
                # cannot log "exception was never retrieved".
                self._start_attempt.exception()
            self._start_attempt = None
        # Schedule the async teardown in a *tracked* task: an untracked task is
        # only weakly referenced by the loop and can be garbage-collected (or
        # cancelled at loop shutdown) before it ever runs.
        if self._stop_task is None or self._stop_task.done():
            try:
                self._stop_task = asyncio.create_task(self._stop_controller())
            except RuntimeError:
                self._stop_task = None
                _LOGGER.warning(
                    "stop() called without a running event loop; "
                    "controller teardown was not scheduled - use astop() from async code"
                )

    async def astop(self) -> None:
        """Stop the handler and wait for the full controller teardown.

        Async counterpart of :meth:`stop` for consumers that must not proceed
        until the connection is completely closed.

        The teardown is shielded from caller cancellation: cancelling an
        ``astop()`` caller re-raises ``CancelledError`` to that caller while
        the teardown task keeps running in the background, and the task
        reference is retained so a later :meth:`start` or :meth:`astop` waits
        for its actual completion.
        """
        self.stop()
        await self._finish_stop_task()

    async def _finish_stop_task(self) -> None:
        """Wait for the tracked controller teardown to actually complete.

        The teardown task is awaited through ``asyncio.shield`` so cancelling
        the *caller* cannot cancel the teardown mid-flight (which would leave
        the connection detached but the socket possibly not closed). On caller
        cancellation the ``CancelledError`` propagates while the shielded task
        runs on, and ``self._stop_task`` is retained so the next
        ``start()``/``astop()`` awaits its real completion.

        The old task's outcome is inspected rather than assumed: a teardown
        task that was itself cancelled (e.g. at loop shutdown, or by a
        pre-shield caller) is re-run, because completion of the wait is not
        completion of the teardown. Unexpected teardown failures propagate
        (``_stop_controller`` already contains ordinary exceptions, so only
        ``BaseException`` escapes here).
        """
        while (stop_task := self._stop_task) is not None:
            try:
                await asyncio.shield(stop_task)
            except asyncio.CancelledError:
                current = asyncio.current_task()
                if current is not None and current.cancelling():
                    # The caller was cancelled: propagate, keeping the
                    # shielded teardown running and its reference retained.
                    raise
                if stop_task.cancelled():
                    # The teardown task itself was cancelled before finishing:
                    # the controller may still hold a half-closed connection,
                    # so run the teardown again and await the fresh task.
                    _LOGGER.warning("Controller teardown was cancelled; re-running it")
                    if self._stop_task is stop_task:
                        self._stop_task = asyncio.create_task(self._stop_controller())
                    continue
                raise
            if self._stop_task is stop_task:
                self._stop_task = None

    async def _stop_controller(self) -> None:
        """Stop the controller asynchronously."""
        try:
            await self._controller.stop()
        except Exception:
            _LOGGER.exception("Error while stopping controller")

    def _invoke_callback(self, callback: Callable[..., None], *args: Any) -> None:
        """Invoke a user callback, logging instead of propagating exceptions.

        A consumer callback raising must never kill the reconnect machinery or
        make a successful connection look failed.
        """
        try:
            callback(*args)
        except Exception:
            _LOGGER.exception("Error in %s callback", getattr(callback, "__name__", repr(callback)))

    def _on_starter_task_done(self, task: asyncio.Task[None]) -> None:
        """Safety net: surface a reconnect task that died unexpectedly."""
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            _LOGGER.error("Reconnect task died unexpectedly: %r", exc)

    async def _starter(
        self,
        initial_delay: int = 0,
        first_attempt: asyncio.Future[None] | None = None,
    ) -> None:
        """Attempt to connect with exponential backoff.

        When ``first_attempt`` is given, it mirrors the outcome of the first
        connection attempt so ``start()`` can await it: success resolves it,
        the first failure records the exception (while this loop keeps
        retrying in the background), and cancellation or a stop cancels it -
        a cancelled attempt never reports success.
        """
        delay = self._time_between_reconnects

        try:
            while not self._stopped:
                try:
                    # Check circuit breaker reset
                    if (
                        self._last_failure_time
                        and time.monotonic() - self._last_failure_time > CIRCUIT_BREAKER_RESET_TIME
                    ):
                        self._failure_count = 0
                        self._last_failure_time = None

                    # Circuit breaker open - pause
                    if self._failure_count >= CIRCUIT_BREAKER_FAILURES:
                        _LOGGER.warning(
                            "Circuit breaker open - pausing %ds", CIRCUIT_BREAKER_RESET_TIME
                        )
                        await asyncio.sleep(CIRCUIT_BREAKER_RESET_TIME)
                        self._failure_count = 0

                    if initial_delay:
                        self._invoke_callback(self.on_retrying, initial_delay)
                        self._controller._metrics.reconnect_attempts += 1
                        await asyncio.sleep(initial_delay)
                        initial_delay = 0

                    # Re-check after the sleeps above: stop() may have run while
                    # we waited, and opening a fresh connection past that point
                    # would leave a socket nothing ever closes.
                    if self._stopped:
                        return

                    await self._controller.start()

                    # Success - reset circuit breaker
                    self._failure_count = 0
                    self._last_failure_time = None

                    if self._disconnect_debounce_task:
                        self._disconnect_debounce_task.cancel()
                        self._disconnect_debounce_task = None

                    # Mark connected BEFORE invoking the announcement callbacks
                    # so a consumer that reads ``connected`` from inside
                    # on_started/on_reconnected (e.g. a Home Assistant
                    # availability fan-out) observes True, not the stale False.
                    # Capture the prior state first to preserve the
                    # reconnect-vs-first-time decision. The callbacks are
                    # exception-guarded, so ordering the flag first cannot
                    # strand it.
                    was_connected = self._is_connected
                    self._is_connected = True

                    if self._first_time:
                        self._first_time = False
                        self._outage_started = None
                        self._invoke_callback(self.on_started, self._controller)
                    elif not was_connected:
                        self._complete_outage()
                        self._invoke_callback(self.on_reconnected, self._controller)
                    if first_attempt is not None and not first_attempt.done():
                        first_attempt.set_result(None)
                    # Only clear the reference if it points at THIS task;
                    # clearing someone else's reference would let stop() miss it.
                    if self._starter_task is asyncio.current_task():
                        self._starter_task = None
                    return

                except asyncio.CancelledError:
                    raise
                except Exception as err:
                    self._failure_count += 1
                    self._last_failure_time = time.monotonic()
                    self._controller._metrics.reconnect_attempts += 1
                    if self._outage_started is not None:
                        self._outage_failures += 1

                    if isinstance(err, _EXPECTED_START_ERRORS):
                        _LOGGER.error(
                            "Connection failed: %s (failure %d/%d)",
                            err,
                            self._failure_count,
                            CIRCUIT_BREAKER_FAILURES,
                        )
                    else:
                        # An unexpected exception anywhere in the start path
                        # (including one escaping a consumer's code) must not
                        # silently end reconnection forever.
                        _LOGGER.exception(
                            "Unexpected error during connection attempt (failure %d/%d)",
                            self._failure_count,
                            CIRCUIT_BREAKER_FAILURES,
                        )

                    if first_attempt is not None and not first_attempt.done():
                        first_attempt.set_exception(err)

                    self._invoke_callback(self.on_retrying, delay)
                    await asyncio.sleep(delay)
                    # Grow the backoff without the old truncation degeneracy
                    # (int(1 * 1.5) == 1 forever; a delay of 0 hot-looped).
                    delay = min(max(delay + 1, int(delay * 1.5)), MAX_RECONNECT_DELAY)
        finally:
            # The attempt may end unresolved (stop() flipped _stopped before a
            # result, or this task was cancelled): never leave start() hanging
            # or reporting success.
            if first_attempt is not None and not first_attempt.done():
                first_attempt.cancel()

    def _on_disconnect(self, controller: ICBaseController, exc: Exception | None) -> None:
        """Handle disconnection."""
        if self._stopped:
            return

        _LOGGER.warning("Disconnected from %s: %s", controller.host, exc)
        # Several disconnect paths can fire for one dead connection; only the
        # first (while the outage is not yet open) marks its start.
        if self._outage_started is None and not self._first_time:
            self._outage_started = (datetime.now(UTC), time.monotonic())
            self._outage_failures = 0
        self._is_connected = False

        # Debounced disconnect notification
        if self._disconnect_debounce_task:
            self._disconnect_debounce_task.cancel()
        self._disconnect_debounce_task = asyncio.create_task(
            self._delayed_disconnect(controller, exc)
        )

        # Start reconnection - unless one is already in flight (multiple
        # disconnect paths can fire for the same dead connection)
        if not self._starter_task or self._starter_task.done():
            self._starter_task = asyncio.create_task(self._starter(self._time_between_reconnects))
            self._starter_task.add_done_callback(self._on_starter_task_done)

    def _complete_outage(self) -> None:
        """Close the open outage (if any) into ``last_outage``."""
        started = self._outage_started
        self._outage_started = None
        if started is None:
            return
        disconnected_at, started_mono = started
        self._last_outage = ICOutage(
            disconnected_at=disconnected_at,
            reconnected_at=datetime.now(UTC),
            duration=max(0.0, time.monotonic() - started_mono),
            reconnect_attempts=self._outage_failures,
        )
        self._outage_failures = 0

    async def _delayed_disconnect(
        self, controller: ICBaseController, exc: Exception | None
    ) -> None:
        """Notify about disconnection after debounce period."""
        try:
            await asyncio.sleep(self._disconnect_debounce_time)
        except asyncio.CancelledError:
            return
        if not self._is_connected:
            self._invoke_callback(self.on_disconnected, controller, exc)

    def subscribe(
        self,
        objnam: str | None,
        callback: Callable[[ICModelController, Mapping[str, dict[str, Any] | None]], None],
    ) -> Callable[[], None]:
        """Subscribe to model updates for one object (``None`` for all objects).

        Forwards to :meth:`ICModelController.subscribe` on the managed
        controller, so consumers holding only the handler (the common Home
        Assistant setup, where the handler claims the single
        ``set_updated_callback`` slot) can register any number of per-object
        listeners. Returns a zero-argument callable that removes the
        subscription.

        Raises:
            TypeError: If the managed controller is not an ICModelController.
        """
        controller = self._controller
        if not isinstance(controller, ICModelController):
            raise TypeError(
                "subscribe() requires the handler to manage an ICModelController, "
                f"got {type(controller).__name__}"
            )
        return controller.subscribe(objnam, callback)

    def _on_model_updated(
        self, controller: ICModelController, updates: Mapping[str, dict[str, Any] | None]
    ) -> None:
        """Internal callback that forwards to user callback."""
        self._invoke_callback(self.on_updated, controller, updates)

    # Override these methods or assign callables to handle events
    def on_started(self, controller: ICBaseController) -> None:
        """Called on initial connection. Override or replace to handle."""

    def on_reconnected(self, controller: ICBaseController) -> None:
        """Called on reconnection after disconnect. Override or replace to handle."""

    def on_disconnected(self, controller: ICBaseController, exc: Exception | None) -> None:
        """Called after debounce period if still disconnected. Override or replace to handle."""

    def on_retrying(self, delay: int) -> None:
        """Called before retry attempt. Override or replace to handle."""
        _LOGGER.info("Retrying in %ds", delay)

    def on_updated(
        self, controller: ICModelController, updates: Mapping[str, dict[str, Any] | None]
    ) -> None:
        """Called when model is updated. Override or replace to handle.

        An entry with value ``None`` marks an object removed from the model
        during reconnect reconciliation (equipment deleted at the panel).
        """
