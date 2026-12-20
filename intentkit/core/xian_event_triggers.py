from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from itertools import batched
from typing import Any

import aiohttp
from pydantic import ValidationError
from redis.asyncio import Redis
from xian_py import XianAsync
from xian_py.event_filters import build_event_query
from xian_py.exception import XianException
from xian_py.models import IndexedEvent, IndexedEventPage
from xian_py.projectors import merged_event_payload

from intentkit.config.config import config
from intentkit.config.db import get_session
from intentkit.core.autonomous import update_autonomous_task_status
from intentkit.models.agent.db import AgentTable
from intentkit.models.autonomous import (
    AutonomousExecutionTrigger,
    AutonomousTask,
    AutonomousTaskStatus,
    AutonomousTaskTable,
    AutonomousTaskTriggerType,
    XianDexPriceChangeTrigger,
    XianEventTrigger,
)
from intentkit.models.team import Team
from intentkit.wallets.xian_networks import get_xian_network_config, is_xian_network

from app.entrypoints.autonomous import run_autonomous_task

logger = logging.getLogger(__name__)

_QUERIES_PER_SOCKET = 32
_RECONNECT_DELAYS = [1, 2, 4, 8, 16, 30]
_CURSOR_PREFIX = "intentkit:xian_event_trigger:cursor:"
_LAST_RUN_PREFIX = "intentkit:xian_event_trigger:last_run:"
_DEX_BASELINE_PREFIX = "intentkit:xian_event_trigger:dex_baseline:"


@dataclass(frozen=True)
class XianEventTask:
    runtime_id: str
    team_id: str
    owner_user_id: str
    target_agent_id: str
    network_id: str
    task_id: str
    prompt: str
    has_memory: bool
    trigger: XianEventTrigger

    @property
    def source_key(self) -> tuple[str, str]:
        fields = dict(sorted((self.trigger.filters or {}).items()))
        return self.network_id, build_event_query(self.trigger.contract, self.trigger.event, fields)

    @property
    def cursor_key(self) -> str:
        return f"{_CURSOR_PREFIX}{self.runtime_id}"

    @property
    def last_run_key(self) -> str:
        return f"{_LAST_RUN_PREFIX}{self.runtime_id}"

    def dex_baseline_key(self, pair_key: str) -> str:
        return f"{_DEX_BASELINE_PREFIX}{self.runtime_id}:{pair_key}"


def _enabled_event_task(row: AutonomousTaskTable) -> AutonomousTask | None:
    try:
        task = AutonomousTask.model_validate(row)
    except ValidationError:
        logger.warning("Skipping invalid autonomous task %s", row.id)
        return None
    if task.enabled and task.trigger_type == AutonomousTaskTriggerType.XIAN_EVENT:
        return task
    return None


def build_xian_ws_url(rpc_url: str) -> str:
    if rpc_url.startswith("https://"):
        return f"wss://{rpc_url.removeprefix('https://')}/websocket"
    return f"ws://{rpc_url.removeprefix('http://')}/websocket"


def build_xian_event_prompt(
    task: XianEventTask,
    event: IndexedEvent,
    *,
    trigger_metrics: dict[str, Any] | None = None,
) -> str:
    payload = merged_event_payload(event)
    context = {
        "network_id": task.network_id,
        "contract": event.contract,
        "event": event.event,
        "event_id": event.id,
        "tx_hash": event.tx_hash,
        "block_height": event.block_height,
        "signer": event.signer,
        "caller": event.caller,
        "payload": payload,
    }
    if trigger_metrics:
        context["trigger_metrics"] = trigger_metrics
    context_json = json.dumps(context, sort_keys=True, ensure_ascii=True)
    return (
        "A Xian event trigger fired for this autonomous task.\n"
        "Use the following indexed event context as the authoritative trigger "
        "payload before deciding what to do.\n"
        f"{context_json}\n\n"
        "Original autonomous task instructions:\n"
        f"{task.prompt}"
    )


def _payload_decimal(payload: dict[str, Any], field_name: str) -> Decimal:
    raw = payload.get(field_name)
    if raw is None:
        raise ValueError(f"missing payload field '{field_name}'")
    if isinstance(raw, dict) and "__fixed__" in raw:
        raw = raw["__fixed__"]
    try:
        return Decimal(str(raw))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"payload field '{field_name}' is not numeric: {raw!r}") from exc


def _compute_dex_price_metrics(
    *,
    payload: dict[str, Any],
    trigger: XianDexPriceChangeTrigger,
    baseline_price: Decimal,
) -> tuple[str, Decimal, dict[str, Any]]:
    pair_value = payload.get(trigger.pair_field)
    if pair_value is None:
        raise ValueError(f"missing payload field '{trigger.pair_field}' for dex price trigger")
    reserve0 = _payload_decimal(payload, trigger.reserve0_field)
    reserve1 = _payload_decimal(payload, trigger.reserve1_field)
    if reserve0 <= 0 or reserve1 <= 0:
        raise ValueError("dex price trigger reserves must be greater than 0")

    if trigger.price_base == "token0_per_token1":
        current_price = reserve0 / reserve1
    else:
        current_price = reserve1 / reserve0

    if baseline_price <= 0:
        raise ValueError("baseline dex price must be greater than 0")

    signed_change_pct = ((current_price - baseline_price) / baseline_price) * 100
    absolute_change_pct = abs(signed_change_pct)
    metrics = {
        "pair": str(pair_value),
        "price_before": str(baseline_price),
        "price_after": str(current_price),
        "price_change_pct": float(signed_change_pct),
        "price_change_pct_abs": float(absolute_change_pct),
        "price_base": trigger.price_base,
        "reserve0": str(reserve0),
        "reserve1": str(reserve1),
    }
    return str(pair_value), current_price, metrics


class XianEventTriggerService:
    def __init__(
        self,
        redis_client: Redis,
        *,
        session: aiohttp.ClientSession | None = None,
        batch_limit: int | None = None,
        poll_interval_seconds: float | None = None,
    ) -> None:
        self.redis = redis_client
        self.batch_limit = (
            batch_limit if batch_limit is not None else config.xian_event_trigger_batch_limit
        )
        self.poll_interval_seconds = (
            poll_interval_seconds
            if poll_interval_seconds is not None
            else config.xian_event_trigger_poll_interval_seconds
        )
        self._external_session = session
        self._session = session
        self._tasks: dict[str, XianEventTask] = {}
        self._tasks_by_source: dict[tuple[str, str], set[str]] = defaultdict(set)
        self._task_drains: dict[str, asyncio.Task[None]] = {}
        # Highest websocket block still to read per task. Zero is a normal poll.
        self._task_pending: dict[str, int] = {}
        self._network_listeners: dict[tuple[str, tuple[str, ...]], asyncio.Task[None]] = {}
        self._periodic_task: asyncio.Task[None] | None = None
        self._closed = False

    @property
    def session(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession()
        return self._session

    async def start(self) -> None:
        if not config.xian_event_trigger_enabled:
            logger.info("Xian event trigger service disabled by config")
            return
        if self._periodic_task is None:
            self._periodic_task = asyncio.create_task(self._periodic_sync_loop())

    async def close(self) -> None:
        self._closed = True
        for task in self._network_listeners.values():
            task.cancel()
        if self._periodic_task is not None:
            self._periodic_task.cancel()
        for task in self._task_drains.values():
            task.cancel()
        await asyncio.gather(
            *self._network_listeners.values(),
            *([self._periodic_task] if self._periodic_task else []),
            *self._task_drains.values(),
            return_exceptions=True,
        )
        self._network_listeners.clear()
        self._task_drains.clear()
        if self._session is not None and not self._external_session:
            await self._session.close()
        self._session = None

    async def refresh(self, task_rows: list[AutonomousTaskTable]) -> None:
        if not config.xian_event_trigger_enabled:
            return

        refreshed_tasks: dict[str, XianEventTask] = {}

        async with get_session() as db:
            for row in task_rows:
                task_model = _enabled_event_task(row)
                if (
                    task_model is None
                    or task_model.xian_event is None
                    or not task_model.target_agent_id
                ):
                    continue

                target_agent = await db.get(AgentTable, task_model.target_agent_id)
                if target_agent is None or target_agent.archived_at is not None:
                    continue
                if not is_xian_network(target_agent.network_id):
                    continue

                owner = await Team.get_owner(task_model.team_id)
                if not owner:
                    continue

                task = XianEventTask(
                    runtime_id=f"{task_model.team_id}-{task_model.id}",
                    team_id=task_model.team_id,
                    owner_user_id=owner,
                    target_agent_id=task_model.target_agent_id,
                    network_id=str(target_agent.network_id),
                    task_id=task_model.id,
                    prompt=task_model.prompt,
                    has_memory=bool(task_model.has_memory),
                    trigger=task_model.xian_event,
                )
                refreshed_tasks[task.runtime_id] = task
        await self.install_tasks(refreshed_tasks)

    async def install_tasks(self, refreshed_tasks: dict[str, XianEventTask]) -> None:
        """Share listener and cursor lifecycle across both scheduler versions."""
        changed = {key: old for key, old in self._tasks.items() if old != refreshed_tasks.get(key)}
        await self._retire_tasks(set(changed))
        active = dict(self._tasks)
        refreshed_sources: dict[tuple[str, str], set[str]] = defaultdict(set)
        for key, task in refreshed_tasks.items():
            previous = changed.get(key)
            try:
                if previous and previous.source_key != task.source_key:
                    await self._seed_cursor(task, reset=True)
                elif key not in active and previous is None:
                    await self._seed_cursor(task)
            except XianException:
                logger.warning("Cannot initialize Xian task %s, retrying on refresh", key)
                continue
            active[key] = task
            refreshed_sources[task.source_key].add(key)

        self._tasks = active
        self._tasks_by_source = refreshed_sources
        await self._sync_network_listeners()

    async def _retire_tasks(self, changed: set[str]) -> None:
        # Retire changed tasks before yielding. Pending notifications and the
        # periodic poll must not restart a drain while its replacement seeds.
        self._tasks = {key: task for key, task in self._tasks.items() if key not in changed}
        stopping = [self._task_drains[key] for key in changed if key in self._task_drains]
        for drain in stopping:
            drain.cancel()
        await asyncio.gather(*stopping, return_exceptions=True)
        for key in changed:
            self._task_pending.pop(key, None)
            self._task_drains.pop(key, None)

    async def _sync_network_listeners(self) -> None:
        queries: dict[str, list[str]] = defaultdict(list)
        for network_id, query in self._tasks_by_source:
            queries[network_id].append(query)
        required = {
            (network, batch)
            for network, names in queries.items()
            for batch in batched(sorted(names), _QUERIES_PER_SOCKET)
        }
        obsolete = [
            self._network_listeners.pop(key) for key in self._network_listeners.keys() - required
        ]
        for listener in obsolete:
            listener.cancel()
        await asyncio.gather(*obsolete, return_exceptions=True)
        for key in required:
            listener = self._network_listeners.get(key)
            if listener is None or listener.done():
                self._network_listeners[key] = asyncio.create_task(
                    self._network_listener_loop(*key)
                )

    async def request_sync(self, runtime_id: str, *, through_height: int = 0) -> None:
        if runtime_id not in self._tasks:
            return
        self._task_pending[runtime_id] = max(through_height, self._task_pending.get(runtime_id, 0))
        active = self._task_drains.get(runtime_id)
        if active is None or active.done():
            self._task_drains[runtime_id] = asyncio.create_task(self._drain_task(runtime_id))

    async def request_sync_all(self) -> None:
        for runtime_id in list(self._tasks):
            await self.request_sync(runtime_id)

    async def _periodic_sync_loop(self) -> None:
        while not self._closed:
            try:
                await self.request_sync_all()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Periodic Xian event trigger sync failed")
            await asyncio.sleep(self.poll_interval_seconds)

    async def _network_listener_loop(self, network_id: str, queries: tuple[str, ...]) -> None:
        ws_url = build_xian_ws_url(get_xian_network_config(network_id).rpc_url)
        delay_idx = 0
        while not self._closed:
            try:
                async with self.session.ws_connect(ws_url, heartbeat=20.0) as ws:
                    logger.info(
                        "Connected Xian event trigger websocket for %s",
                        network_id,
                    )
                    for request_id, query in enumerate(queries, 1):
                        await ws.send_json(
                            {
                                "jsonrpc": "2.0",
                                "method": "subscribe",
                                "id": request_id,
                                "params": {"query": query},
                            }
                        )
                    async for msg in ws:
                        if msg.type != aiohttp.WSMsgType.TEXT:
                            if msg.type in (
                                aiohttp.WSMsgType.CLOSE,
                                aiohttp.WSMsgType.CLOSING,
                                aiohttp.WSMsgType.CLOSED,
                                aiohttp.WSMsgType.ERROR,
                            ):
                                break
                            continue
                        data = json.loads(msg.data)
                        await self._handle_ws_message(network_id, queries, data)
                        delay_idx = 0
            except asyncio.CancelledError:
                return
            except Exception:
                logger.exception(
                    "Xian event trigger websocket failed for %s",
                    network_id,
                )

            delay = _RECONNECT_DELAYS[min(delay_idx, len(_RECONNECT_DELAYS) - 1)]
            delay_idx += 1
            await asyncio.sleep(delay)

    async def _handle_ws_message(
        self, network_id: str, queries: tuple[str, ...], data: dict[str, Any]
    ) -> None:
        if "error" in data:
            raise RuntimeError(f"Node rejected Xian subscription {data.get('id')}")
        result = data.get("result", {})
        event_data = result.get("data", {})
        if event_data.get("type") != "xian/event/Tx":
            return
        request_id = data.get("id")
        if type(request_id) is not int or not 1 <= request_id <= len(queries):
            return
        query = queries[request_id - 1]
        if result.get("query") != query:
            return
        # The node has already selected the emission. A receipt can contain
        # other events, so never fan it out by scanning its attributes.
        height = int(event_data["value"]["TxResult"]["height"])
        for runtime_id in self._tasks_by_source.get((network_id, query), ()):
            await self.request_sync(runtime_id, through_height=height)

    async def _seed_cursor(self, task: XianEventTask, *, reset: bool = False) -> None:
        if reset:
            await self.redis.delete(task.cursor_key)
        elif await self.redis.exists(task.cursor_key):
            return
        async with self._xian_client(task.network_id) as client:
            page = await client.event_page(
                task.trigger.contract,
                task.trigger.event,
                filters=task.trigger.filters,
                limit=self.batch_limit,
            )
        if task.trigger.dex_price_change is not None and page.items:
            await self._update_dex_baseline_from_event(task, page.items[0])
        await self.redis.set(task.cursor_key, page.scanned_id)

    async def _drain_task(self, runtime_id: str) -> None:
        try:
            while runtime_id in self._tasks and runtime_id in self._task_pending:
                height = self._task_pending.pop(runtime_id)
                await self._sync_task(self._tasks[runtime_id], through_height=height)
        except Exception:
            logger.exception("Xian event sync failed for %s, retrying on next poll", runtime_id)
        finally:
            self._task_drains.pop(runtime_id, None)
            self._task_pending.pop(runtime_id, None)

    async def _sync_task(self, task: XianEventTask, *, through_height: int = 0) -> None:
        # A Tx can arrive a block before BDS exposes its events. Briefly
        # retry only this task, then leave longer gaps to periodic recovery.
        retries = 10
        indexed_height = 0
        cursor = await self._get_cursor(task)
        async with self._xian_client(task.network_id) as client:
            while True:
                page = await client.event_page(
                    task.trigger.contract,
                    task.trigger.event,
                    filters=task.trigger.filters,
                    limit=self.batch_limit,
                    after_id=cursor,
                )
                await self._consume_page(task, page, cursor)
                cursor = page.scanned_id
                if page.items:
                    indexed_height = page.items[-1].block_height or 0
                if page.full:
                    continue
                if indexed_height >= through_height or retries == 0:
                    return
                retries -= 1
                await asyncio.sleep(0.2)

    async def _consume_page(self, task: XianEventTask, page: IndexedEventPage, cursor: int) -> None:
        for event in page.items:
            if event.id is None or not cursor < event.id <= page.scanned_id:
                raise ValueError("Invalid event page ordering")
            await self._process_event(task, event)
            cursor = event.id
            await self.redis.set(task.cursor_key, cursor)

        if page.scanned_id > cursor:
            await self.redis.set(task.cursor_key, page.scanned_id)

    async def _dispatch_event(
        self,
        task: XianEventTask,
        event: IndexedEvent,
        *,
        trigger_metrics: dict[str, Any] | None = None,
    ) -> None:
        if not await self._passes_cooldown(task):
            return

        await update_autonomous_task_status(
            task.team_id,
            task.task_id,
            AutonomousTaskStatus.RUNNING,
            None,
        )
        try:
            await run_autonomous_task(
                task.team_id,
                task.owner_user_id,
                task.task_id,
                build_xian_event_prompt(
                    task,
                    event,
                    trigger_metrics=trigger_metrics,
                ),
                task.has_memory,
                task.target_agent_id,
                AutonomousExecutionTrigger.XIAN_EVENT,
            )
            await self.redis.set(task.last_run_key, str(time.time()))
            await update_autonomous_task_status(
                task.team_id,
                task.task_id,
                AutonomousTaskStatus.WAITING,
                None,
            )
        except Exception:
            logger.exception(
                "Failed to execute Xian event trigger task %s",
                task.runtime_id,
            )
            await update_autonomous_task_status(
                task.team_id,
                task.task_id,
                AutonomousTaskStatus.ERROR,
                None,
            )

    async def _passes_cooldown(self, task: XianEventTask) -> bool:
        cooldown = task.trigger.cooldown_seconds
        if cooldown <= 0:
            return True
        raw = await self.redis.get(task.last_run_key)
        if raw is None:
            return True
        try:
            last_run = float(raw)
        except (TypeError, ValueError):
            return True
        return (time.time() - last_run) >= cooldown

    async def _get_cursor(self, task: XianEventTask) -> int:
        raw = await self.redis.get(task.cursor_key)
        if raw is None:
            await self._seed_cursor(task)
            raw = await self.redis.get(task.cursor_key)
        try:
            return int(raw or 0)
        except (TypeError, ValueError):
            return 0

    async def _process_event(
        self,
        task: XianEventTask,
        event: IndexedEvent,
    ) -> None:
        if task.trigger.dex_price_change is None:
            await self._dispatch_event(task, event)
            return

        evaluation = await self._evaluate_dex_price_change(task, event)
        if evaluation is None:
            return
        await self._dispatch_event(
            task,
            event,
            trigger_metrics=evaluation,
        )

    async def _evaluate_dex_price_change(
        self,
        task: XianEventTask,
        event: IndexedEvent,
    ) -> dict[str, Any] | None:
        trigger = task.trigger.dex_price_change
        if trigger is None:
            return None

        payload = merged_event_payload(event)
        pair_value = payload.get(trigger.pair_field)
        if pair_value is None:
            logger.warning(
                "Skipping dex price trigger for %s: missing pair field %s",
                task.runtime_id,
                trigger.pair_field,
            )
            return None

        baseline_key = task.dex_baseline_key(str(pair_value))
        baseline_raw = await self.redis.get(baseline_key)
        if baseline_raw is None:
            await self._update_dex_baseline_from_event(task, event)
            return None

        try:
            baseline_data = json.loads(str(baseline_raw))
            baseline_price = Decimal(str(baseline_data["price"]))
        except (
            KeyError,
            TypeError,
            ValueError,
            InvalidOperation,
            json.JSONDecodeError,
        ):
            await self._update_dex_baseline_from_event(task, event)
            return None

        try:
            _, current_price, metrics = _compute_dex_price_metrics(
                payload=payload,
                trigger=trigger,
                baseline_price=baseline_price,
            )
        except ValueError as exc:
            logger.warning(
                "Skipping dex price trigger for %s on event %s: %s",
                task.runtime_id,
                event.id,
                exc,
            )
            return None

        await self.redis.set(
            baseline_key,
            json.dumps(
                {
                    "event_id": event.id,
                    "price": str(current_price),
                    "block_height": event.block_height,
                },
                sort_keys=True,
            ),
        )

        absolute_change = Decimal(str(metrics["price_change_pct_abs"]))
        if absolute_change < Decimal(str(trigger.threshold_pct)):
            return None

        signed_change = Decimal(str(metrics["price_change_pct"]))
        if trigger.direction == "up" and signed_change <= 0:
            return None
        if trigger.direction == "down" and signed_change >= 0:
            return None
        return metrics

    async def _update_dex_baseline_from_event(
        self,
        task: XianEventTask,
        event: IndexedEvent,
    ) -> None:
        trigger = task.trigger.dex_price_change
        if trigger is None:
            return
        payload = merged_event_payload(event)
        try:
            pair_key, current_price, _ = _compute_dex_price_metrics(
                payload=payload,
                trigger=trigger,
                baseline_price=Decimal("1"),
            )
        except ValueError:
            return
        await self.redis.set(
            task.dex_baseline_key(pair_key),
            json.dumps(
                {
                    "event_id": event.id,
                    "price": str(current_price),
                    "block_height": event.block_height,
                },
                sort_keys=True,
            ),
        )

    def _xian_client(self, network_id: str) -> XianAsync:
        network = get_xian_network_config(network_id)
        return XianAsync(network.rpc_url, chain_id=network.chain_id)
