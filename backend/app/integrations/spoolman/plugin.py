# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Spoolman REST API client — filament-spool lookup by id, listing and search.

Spoolman is intended for trusted-network deployment and requires no
authentication. The label title is composed from the spool's filament
vendor + name; primary_id is prefixed with '#' to read like an entity id
on the printed label.

The listing (#242, #383) is newest first. A blank query uses Spoolman's own paging; a query is
matched here over the spools Spoolman lists (at most :data:`SCAN_MAX`), because Spoolman's
filters match one field each and cannot combine "Bambu" in the vendor with "red" in the name.
"""

from __future__ import annotations

import asyncio
import math
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.integrations.base import SearchHits
from app.integrations.live_config import StoreBoundPlugin, read_json_bounded
from app.integrations.spoolman.swatch import (
    DEFAULT_SWATCH_KEYS,
    SwatchKeys,
    build_swatch,
    color_hexes,
)
from app.schemas.label_data import LabelData
from app.schemas.lookup import LookupHit
from app.schemas.spool_swatch import SpoolSwatch
from app.services.errors import AppLookupNotFoundError
from app.settings_store.registry import (
    SPOOLMAN_LABEL_KEY_SETTINGS,
    SPOOLMAN_LABEL_TITLE_SOURCE_KEY,
)

# Spool ids are integers. Anything else (dot-segments included) would change the request path.
_SPOOL_ID = re.compile(r"[0-9]{1,20}")

#: Spools one listing request asks for while a query is matched (~1 KiB each, far below the
#: response limit of ``read_json_bounded``).
SCAN_PAGE = 250
#: Most spools a query is matched over; a larger collection is matched over its newest ones.
SCAN_MAX = 2000
#: How long one scan serves later searches (and "show more") before Spoolman is read again.
SCAN_TTL_S = 30.0
#: How long one scan may read before it answers with the pages it has. Below
#: ``LOOKUP_DEADLINE_S`` (15 s), so a slow Spoolman with a big collection still gets an answer.
SCAN_BUDGET_S = 10.0

#: Characters of each text field (vendor, filament, material, location, lot) a query is matched
#: against. A hostile Spoolman can answer fields of megabytes; folding them again for every word of
#: every search held the event loop for over a second (audit 1.8.0 run 1, R1-4). Real names are
#: far shorter; what lies beyond the cap is not searched.
SEARCH_FIELD_CHARS = 512

#: The clock of the scan cache (seam for tests).
_clock = time.monotonic


class _ConfigChangedError(Exception):
    """The Spoolman address changed while a scan was reading its pages."""


@dataclass
class _Scan:
    """The newest spools of one Spoolman address, read at one moment."""

    base_url: str
    taken_at: float
    spools: tuple[tuple[Mapping[str, Any], int], ...]
    #: Spoolman has more spools than were read (the cap stopped the scan).
    truncated: bool
    #: The folded search text of each spool, in the order of ``spools``; built by the first search
    #: that looks at the text, and kept as long as the scan is (audit 1.8.0 run 2, R2-4).
    texts: tuple[str, ...] | None = None


#: ``41-50``, ``#41-#50``, ``41..50`` or with an en dash, standing alone: the spools with these ids.
#: Not inside a word, so a lot number such as ``LOT-2024-11`` stays text.
_RANGE = re.compile(r"(?<!\S)#?([0-9]{1,20})\s*(?:-|\N{EN DASH}|\.\.)\s*#?([0-9]{1,20})(?!\S)")
_HASH_ID = re.compile(r"#([0-9]{1,20})")


@dataclass(frozen=True)
class _Term:
    """One word of a query. A spool matches a query when it matches every term."""

    text: str = ""
    #: The id a number names: matched whole against the spool id (and, without ``#``, as text).
    spool_id: int | None = None
    id_only: bool = False
    low: int | None = None
    high: int | None = None

    def matches(self, spool_id: int, texts: str) -> bool:
        if self.low is not None and self.high is not None:
            return self.low <= spool_id <= self.high
        if self.spool_id == spool_id:
            return True
        return not self.id_only and self.text in texts


def _terms(query: str) -> list[_Term]:
    """The words of ``query``: id ranges, ``#id``, numbers and text, lower-cased."""
    terms: list[_Term] = []

    def take_range(match: re.Match[str]) -> str:
        first, last = int(match[1]), int(match[2])
        terms.append(_Term(low=min(first, last), high=max(first, last)))
        return " "

    rest = _RANGE.sub(take_range, query)
    for word in rest.casefold().split():
        if hashed := _HASH_ID.fullmatch(word):
            terms.append(_Term(spool_id=int(hashed[1]), id_only=True))
        elif _SPOOL_ID.fullmatch(word):
            terms.append(_Term(text=word, spool_id=int(word)))
        else:
            terms.append(_Term(text=word))
    return terms


def _obj(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _spool_id(spool: Mapping[str, Any]) -> int | None:
    value = spool.get("id")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _texts(spool: Mapping[str, Any]) -> str:
    """Where a query word is looked for: vendor, filament, material, location and lot.

    Only what the item lookup answers too: a free-text field it does not show (the comment)
    would let a read key probe it by searching.
    """
    filament = _obj(spool.get("filament"))
    values = (
        _obj(filament.get("vendor")).get("name"),
        filament.get("name"),
        filament.get("material"),
        spool.get("location"),
        spool.get("lot_nr"),
    )
    # Each field is cut before it is joined and folded, so the work is bounded whatever Spoolman
    # sends (:data:`SEARCH_FIELD_CHARS`).
    return "\n".join(v[:SEARCH_FIELD_CHARS] for v in values if isinstance(v, str)).casefold()


def _title(spool: Mapping[str, Any]) -> str:
    """The label title: the filament's vendor and name."""
    filament = _obj(spool.get("filament"))
    vendor_name = str(_obj(filament.get("vendor")).get("name") or "Unknown")
    return f"{vendor_name} {filament.get('name') or 'Unknown'}"


def _grams(remaining: object) -> int | None:
    """Grams left, rounded half up (``round`` would show 850 for 850.5, wrong for a weight)."""
    if isinstance(remaining, bool) or not isinstance(remaining, (int, float)):
        return None
    if not math.isfinite(remaining):
        return None
    return math.floor(float(remaining) + 0.5)


def _hit(spool: Mapping[str, Any], spool_id: int) -> LookupHit:
    filament = _obj(spool.get("filament"))
    material, location = filament.get("material"), spool.get("location")
    return LookupHit(
        id=str(spool_id),
        name=_title(spool),
        detail=material if isinstance(material, str) and material.strip() else None,
        location=location if isinstance(location, str) and location.strip() else None,
        remaining_g=_grams(spool.get("remaining_weight")),
        colors=list(color_hexes(filament)),
    )


class SpoolmanNotFoundError(AppLookupNotFoundError):
    """Raised when no Spoolman spool matches the given id."""


class SpoolmanPlugin(StoreBoundPlugin):
    """Spoolman integration plugin.

    Implements the IntegrationPlugin protocol — exposes `name`,
    `display_name`, and an async `lookup` resolving spool-id → LabelData.
    Configuration (base URL + timeout) is read from settings; Spoolman
    requires no authentication, so there is no api_key field.
    """

    name = "spoolman"
    display_name = "Spoolman"

    secret_suffix = None

    def __init__(self) -> None:
        self._init_live()
        self._scan: _Scan | None = None
        # One scan at a time: searches arriving together wait for it and then share it.
        self._scan_lock = asyncio.Lock()
        self._fold_lock = asyncio.Lock()

    async def lookup(self, spool_id: str) -> LabelData:
        """Return LabelData for `spool_id`, or raise SpoolmanNotFoundError."""
        self._require_configured()
        if not _SPOOL_ID.fullmatch(spool_id):
            raise SpoolmanNotFoundError(f"Spool {spool_id!r} not found")
        response, base = await self._get(
            f"/api/v1/spool/{spool_id}",
            lambda _key: {"Accept": "application/json"},
        )

        if response.status_code == 404:
            raise SpoolmanNotFoundError(f"Spool {spool_id!r} not found")
        # 401/403/5xx surface as httpx.HTTPStatusError — callers (AppLookupService)
        # decide whether to treat them as configuration errors vs transient failures.
        response.raise_for_status()

        payload = await read_json_bounded(response)
        if not isinstance(payload, dict):
            raise ValueError(f"Spoolman response for {spool_id!r} is not an object")
        return self._payload_to_label(payload, spool_id, base)

    def _payload_to_label(
        self, payload: dict[str, Any], spool_id: str, base: str | None = None
    ) -> LabelData:
        spoolman_id = payload.get("id")
        if spoolman_id is None:
            raise ValueError(f"Spoolman response for {spool_id!r} is missing required field 'id'")
        secondary_parts: list[str] = []
        remaining = payload.get("remaining_weight")
        if remaining is not None:
            # Round half up — Python's round() and f"{x:.0f}" use banker's rounding,
            # which would display 850 for 850.5. Wrong for a weight label.
            grams = math.floor(float(remaining) + 0.5)
            secondary_parts.append(f"{grams}g remaining")

        return LabelData(
            title=_title(payload),
            primary_id=f"#{spoolman_id}",
            qr_payload=f"{base if base is not None else self._base_url}/spool/show/{spoolman_id}",
            source_app="spoolman",
            secondary=tuple(secondary_parts),
            swatch=self._swatch(payload),
        )

    async def search(self, query: str, *, offset: int, limit: int) -> SearchHits:
        """Spools matching ``query``, newest first; a blank query lists them all.

        Every word must match: a number the spool id or a text, ``#12`` the id only, ``41-50``
        an id range, any other word a part of the vendor, filament name, material, location,
        lot number. Spools whose id is named come first. Archived spools are left
        out (Spoolman's default).
        """
        self._require_configured()
        terms = _terms(query)
        if not terms:
            spools, total, full = await self._list(offset=offset, limit=limit)
            hits = tuple(_hit(s, i) for s in spools if (i := _spool_id(s)) is not None)
            if total is None:
                # No total: a full page may be followed by more, so the list can offer "show more".
                total = offset + len(spools) + (1 if full else 0)
            return SearchHits(hits=hits, total=total)

        scan = await self._scanned()
        # A spool's text is folded once per scan, not once per search or per word, and only when a
        # word looks at it (an id range or ``#id`` does not).
        reads_text = any(t.low is None and not t.id_only for t in terms)
        folded = await self._folded(scan) if reads_text else None
        matched = []
        for index, (spool, spool_id) in enumerate(scan.spools):
            texts = folded[index] if folded is not None else ""
            if all(term.matches(spool_id, texts) for term in terms):
                matched.append((spool, spool_id))

        named = {t.spool_id for t in terms if t.spool_id is not None}
        matched.sort(key=lambda found: (found[1] not in named, -found[1]))
        return SearchHits(
            hits=tuple(_hit(s, i) for s, i in matched[offset : offset + limit]),
            total=len(matched),
            truncated=scan.truncated,
        )

    async def _folded(self, scan: _Scan) -> tuple[str, ...]:
        """The search text of every spool of ``scan``, folded once and then kept with the scan.

        The folding runs in a worker thread: a hostile Spoolman's 2000 spools of 2500 characters
        held the event loop for up to 0.65 s per search (audit 1.8.0 run 2, R2-4). The lock makes
        searches that arrive together wait for the one that folds.
        """
        async with self._fold_lock:
            if scan.texts is None:
                scan.texts = await asyncio.to_thread(
                    lambda: tuple(_texts(spool) for spool, _ in scan.spools)
                )
            return scan.texts

    async def _scanned(self) -> _Scan:
        """The newest spools, from the scan of the last :data:`SCAN_TTL_S` seconds if there is one.

        Typing, "show more" and a changed query all match over the same scan, so one burst of
        searches costs Spoolman one scan, not one each. The scan belongs to the address it read:
        a changed configuration reads again.
        """
        async with self._scan_lock:
            for _attempt in range(2):
                base = self._base_url
                scan = self._scan
                if scan and scan.base_url == base and _clock() - scan.taken_at < SCAN_TTL_S:
                    return scan
                self._scan = None
                try:
                    self._scan = scan = await self._read_scan(base)
                except _ConfigChangedError:
                    continue  # the pages came from two addresses: read again from the new one
                return scan
            raise RuntimeError("The Spoolman address kept changing while its spools were read")

    async def _read_scan(self, base: str) -> _Scan:
        """Reads the listing page by page, newest first, up to :data:`SCAN_MAX` spools.

        Every page must come from ``base``. When :data:`SCAN_BUDGET_S` runs out after at least one
        page, the pages read are the scan and it is marked truncated: it is kept like a whole one,
        so a slow Spoolman is not asked again by every keystroke, and the answer says it is partial.
        """
        page_size = min(SCAN_PAGE, SCAN_MAX)
        found: list[tuple[Mapping[str, Any], int]] = []
        scanned, truncated, pages = 0, False, 0
        try:
            async with asyncio.timeout(SCAN_BUDGET_S):
                while True:
                    spools, total, full = await self._list(
                        offset=scanned, limit=page_size, base=base
                    )
                    pages += 1
                    found.extend((s, i) for s in spools if (i := _spool_id(s)) is not None)
                    scanned += len(spools)
                    # Without a total, a full page means there may be more: only a short one ends.
                    more = full if total is None else scanned < total
                    if not spools or not more:
                        break
                    if scanned >= SCAN_MAX:
                        truncated = True
                        break
        except TimeoutError:
            if pages == 0:
                raise
            truncated = True
        return _Scan(base, _clock(), tuple(found), truncated)

    async def _list(
        self, *, offset: int, limit: int, base: str | None = None
    ) -> tuple[list[Mapping[str, Any]], int | None, bool]:
        """One page of Spoolman's spool listing, newest first.

        Returns the spools, how many spools there are (``None`` when Spoolman did not say) and
        whether the page was full. With ``base``, the page must have been read from that address.
        """
        response, used = await self._get(
            f"/api/v1/spool?sort=id:desc&limit={limit}&offset={offset}",
            lambda _key: {"Accept": "application/json"},
        )
        if base is not None and used != base:
            raise _ConfigChangedError
        response.raise_for_status()
        payload = await read_json_bounded(response)
        if not isinstance(payload, list):
            raise ValueError("Spoolman's spool listing is not a list")
        spools = [s for s in payload if isinstance(s, Mapping)]
        declared = response.headers.get("x-total-count", "")
        return spools, int(declared) if declared.isdigit() else None, len(payload) >= limit

    def _swatch(self, payload: dict[str, Any]) -> SpoolSwatch | None:
        """The swatch label's data (#346), read with the settings as they are now."""
        store = self._store
        if store is None:
            keys, title_source, language, time_zone = DEFAULT_SWATCH_KEYS, "material", "en", "UTC"
        else:
            keys = SwatchKeys(*(str(store.get(k) or "") for k, _ in SPOOLMAN_LABEL_KEY_SETTINGS))
            title_source = str(store.get(SPOOLMAN_LABEL_TITLE_SOURCE_KEY))
            language = str(store.get("general.language"))
            time_zone = str(store.get("general.time_zone"))
        return build_swatch(
            payload,
            keys=keys,
            title_source="name" if title_source == "name" else "material",
            language=language if language in ("en", "de") else "en",
            time_zone=time_zone,
        )
