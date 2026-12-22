"""Private administrator-only dashboard placement backups."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from homeassistant.core import HomeAssistant

from .storage import _ReportingStore

MAX_BACKUP_BYTES = 5_000_000
# Besides the newest copy of every dashboard, this many of the newest others stay.
KEEP_OTHER_BACKUPS = 10


def prune_backups(entries: dict[str, Any], keep_others: int = KEEP_OTHER_BACKUPS) -> dict[str, Any]:
    """The entries to keep (5.18.0).

    The newest copy of each person's dashboard always stays, however old it is;
    of the remaining copies the ``keep_others`` newest stay. An entry that cannot
    be read is kept and never makes another copy dispensable.
    """
    readable = [key for key, record in entries.items() if _complete(record)]
    # Later entries were added later: on equal times the last one is the newest.
    order = {key: index for index, key in enumerate(entries)}
    newest_first = sorted(readable, key=lambda key: (_created(entries[key]), order[key]), reverse=True)
    keep = set(entries) - set(readable)
    subjects: set[tuple[Any, Any]] = set()
    others = 0
    for key in newest_first:
        subject = (entries[key].get("user_id"), entries[key].get("target"))
        if subject not in subjects:
            subjects.add(subject)
            keep.add(key)
        elif others < keep_others:
            others += 1
            keep.add(key)
    return {key: record for key, record in entries.items() if key in keep}


def _created(record: dict[str, Any]) -> datetime:
    created = datetime.fromisoformat(record["created"])
    return created if created.tzinfo else created.replace(tzinfo=timezone.utc)


def _complete(record: Any) -> bool:
    if not isinstance(record, dict) or not isinstance(record.get("before"), dict):
        return False
    if not isinstance(record.get("target"), (str, type(None))) or not isinstance(record.get("user_id"), str):
        return False
    try:
        _created(record)
    except (KeyError, TypeError, ValueError):
        return False
    return True


def _snapshot(before: dict, after: dict) -> dict[str, Any]:
    """Check the size and detach both configurations from the caller."""
    encoded = json.dumps([before, after], allow_nan=False, ensure_ascii=False)
    if len(encoded.encode("utf-8")) > MAX_BACKUP_BYTES:
        raise ValueError("Dashboard backup is too large")
    before, after = json.loads(encoded)
    return {"before": before, "after": after}


class DashboardBackups:
    """Persist detached before/after snapshots before a dashboard write."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        # Home Assistant's Store reads, serializes and writes the file in the executor.
        self._store = _ReportingStore(hass, 1, "ha_vacuum_water_monitor.dashboard_backups")
        self._lock = asyncio.Lock()

    async def _admin(self, user_id: str | None) -> None:
        user = await self._hass.auth.async_get_user(user_id) if user_id else None
        if user is None or not user.is_active or not user.is_admin:
            raise PermissionError("Administrator access required")

    async def _entries(self) -> dict[str, Any]:
        records = await self._store.async_load()
        entries = records.get("entries") if isinstance(records, dict) else None
        return entries if isinstance(entries, dict) else {}

    async def prepare(self, user_id: str | None, target: str | None, before: dict, after: dict) -> str:
        await self._admin(user_id)
        if target is not None and (not isinstance(target, str) or len(target) > 128):
            raise ValueError("Invalid dashboard")
        if not isinstance(before.get("views"), list) or not isinstance(after.get("views"), list):
            raise ValueError("Invalid dashboard configuration")
        # A dashboard can be megabytes of JSON: not in the event loop.
        snapshot = await self._hass.async_add_executor_job(_snapshot, before, after)
        async with self._lock:
            key = uuid4().hex
            entries = {**await self._entries(), key: {
                "user_id": user_id, "target": target,
                "created": datetime.now(timezone.utc).isoformat(), **snapshot}}
            await self._admin(user_id)
            await self._store.async_save({"entries": prune_backups(entries)})
            return key

    async def list(self, user_id: str | None) -> list[dict]:
        await self._admin(user_id)
        async with self._lock:
            entries = await self._entries()
            await self._admin(user_id)
            return [{"id": key, "target": record.get("target"), "created": record.get("created")}
                    for key, record in entries.items()
                    if isinstance(record, dict) and record.get("user_id") == user_id]

    async def get(self, user_id: str | None, key: str) -> dict:
        await self._admin(user_id)
        async with self._lock:
            record = (await self._entries()).get(key)
            await self._admin(user_id)
            if not isinstance(record, dict) or record.get("user_id") != user_id:
                raise ValueError("Backup unavailable")
            return {field: record.get(field) for field in ("target", "created", "before", "after")}
