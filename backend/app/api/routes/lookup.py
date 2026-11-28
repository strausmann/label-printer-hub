# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""REST endpoint for the Lookup aggregate (Phase 6a Task 4).

Routes
------
GET /api/v1/lookup/{app} — list or search the integration's items, newest first (LookupPage)
GET /api/v1/lookup/{app}/{id} — resolve an integration entity and return LookupResult
GET /api/v1/lookup/grocy/batteries/{id} — a few facts about one Grocy battery
GET /api/v1/lookup/grocy/chores/{id} — a few facts about one Grocy chore

Design notes
------------
This is a thin REST wrapper around ``AppLookupService.lookup()``.  The service
already exists (used by the print pipeline and the web app's item view) and does
all the heavy lifting.  The route's job is:

1. Validate ``app`` against the known-apps enum so FastAPI returns 422 for
   unsupported apps before even calling the service.
2. Delegate to the service.
3. Project the returned ``LabelData`` into a ``LookupResult``.

Auth
----
Read scope (a key or a signed-in browser session). The endpoint answers with data from the
connected apps, so it is not public; the QR landing paths only serve the app shell.

Error mapping
-------------
``AppLookupNotFoundError`` propagates to the global exception handler
registered in ``app.api.error_handlers`` which returns 404 ProblemDetail;
``IntegrationNotConfiguredError`` is 503 there too.  ``UnknownAppError`` is 422
``integration_unknown_app`` and ``LookupFailedError`` 502 ``integration_lookup_failed``
(as in the batch print), both with a fixed message.

``UnknownAppError`` cannot be raised here because the ``app`` path parameter is
validated as a ``Literal`` — FastAPI returns 422 before the handler runs.

References:
    docs/superpowers/specs/2026-05-16-phase6a-rest-api-design.md — Lookup section
    docs/superpowers/plans/2026-05-16-phase6a-rest-api.md — Task 4
"""

from __future__ import annotations

from collections.abc import Awaitable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request

from app.auth.dependencies import AuthContext
from app.auth.scope_deps import require_read
from app.integrations.links import web_link_for
from app.schemas.grocy_object import GrocyBatteryResult, GrocyChoreResult
from app.schemas.label_data import LabelData
from app.schemas.lookup import (
    LOOKUP_PAGE_SIZE_MAX,
    LOOKUP_QUERY_MAX,
    LookupPage,
    LookupResult,
)
from app.schemas.print_request import LOOKUP_IDENTIFIER_MAX
from app.services.lookup_service import (
    AppLookupService,
    LookupFailedError,
    SearchUnsupportedError,
    UnknownAppError,
)

router = APIRouter(prefix="/api/v1/lookup", tags=["lookup"])

ReadAuthDep = Annotated[AuthContext, Depends(require_read)]

# Dependency instance — shared across requests within a single process.
# AppLookupService is stateless (reads settings once at construction);
# constructing it at module level avoids per-request overhead.
_lookup_service = AppLookupService()

# A Grocy object id goes into an upstream URL path: digits only, so nothing else can reach it.
GrocyIdPath = Annotated[str, Path(pattern=r"^[0-9]{1,18}$", description="The numeric Grocy id")]

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    422: {"description": "The request names an integration this hub does not have."},
    502: {"description": "The integration failed or its upstream could not be reached."},
}


async def answered[T](call: Awaitable[T]) -> T:
    """Awaits a lookup; an unknown app is 422 and a failed lookup 502, like the batch print.

    The messages are fixed: the exception text can carry the integration's address or its
    upstream's answer (CWE-209). Not found (404) and not configured (503) have their own handlers.
    """
    try:
        return await call
    except UnknownAppError as exc:
        raise HTTPException(
            422,
            detail={
                "error_code": "integration_unknown_app",
                "error_message": "The requested integration is not available.",
            },
        ) from exc
    except LookupFailedError as exc:
        raise HTTPException(
            502,
            detail={
                "error_code": "integration_lookup_failed",
                "error_message": "The integration failed or could not be reached.",
            },
        ) from exc


def _public_link(app: str, internal_url: str | None, request: Request) -> str | None:
    """The link a lookup answers: under the web address, ``None`` without one (ADR 0033).

    Every ``url`` a lookup route answers goes through here; the plugins build it from the
    internal base address (guard: ``tests/integration/api/test_lookup_links_guard.py``).
    """
    return web_link_for(app, internal_url, getattr(request.app.state, "settings_store", None))


# Shared type alias for the app path parameter
AppLiteral = Literal["snipeit", "grocy", "spoolman"]


def _label_data_to_result(app: AppLiteral, entity_id: str, data: LabelData) -> LookupResult:
    """Project ``LabelData`` (internal) into ``LookupResult`` (API).

    ``url`` is the item's page under the integration's web address, ``None`` without one: the
    payload the plugin built carries the internal base address (#247, ADR 0033).
    """
    extra: dict[str, object] = {}
    if data.secondary:
        extra["secondary"] = list(data.secondary)
    if data.swatch is not None:
        # #346: the swatch label's data; the client sends it back as ``data.swatch``.
        extra["swatch"] = data.swatch.model_dump(mode="json")
    return LookupResult(
        app=app,
        id=entity_id,
        name=data.title,
        url=None,  # set by the route from the web address (``_public_link``)
        extra=extra,
    )


#: Deepest page the listing serves; with the largest page size that is a million items.
LOOKUP_PAGE_MAX = 10_000


@router.get(
    "/{app}",
    response_model=LookupPage,
    responses={
        **_ERROR_RESPONSES,
        404: {"description": "The integration cannot list or search its items."},
    },
    summary="List or search an integration's items",
    description=(
        "One page of the integration's items, newest first, for picking several to print "
        "(#242, #383).  A blank ``q`` lists them all.  Spoolman matches every word of ``q`` "
        "against the spool id (a number, ``#12`` for the id only, ``41-50`` for a range) and "
        "against vendor, filament name, material, location, lot number and comment.  "
        "An integration that cannot list its items answers 404 "
        "``integration_search_unsupported``; errors otherwise map like the item lookup.  "
        "The hits carry no links: ``GET /api/v1/lookup/{app}/{id}`` has them."
    ),
)
async def search(
    app: AppLiteral,
    _auth: ReadAuthDep,
    q: Annotated[str, Query(max_length=LOOKUP_QUERY_MAX, description="Words to match")] = "",
    page: Annotated[int, Query(ge=1, le=LOOKUP_PAGE_MAX)] = 1,
    page_size: Annotated[int, Query(ge=1, le=LOOKUP_PAGE_SIZE_MAX)] = 50,
) -> LookupPage:
    try:
        found = await answered(
            _lookup_service.search(app, q, offset=(page - 1) * page_size, limit=page_size)
        )
    except SearchUnsupportedError as exc:
        raise HTTPException(
            404,
            detail={
                "error_code": "integration_search_unsupported",
                "error_message": "This integration cannot list or search its items.",
            },
        ) from exc
    return LookupPage(
        app=app,
        items=list(found.hits),
        page=page,
        page_size=page_size,
        total=found.total,
        truncated=found.truncated,
    )


@router.get(
    "/{app}/{entity_id}",
    response_model=LookupResult,
    responses=_ERROR_RESPONSES,
    summary="Resolve an integration entity",
    description=(
        "Looks up an entity from the given integration app by its identifier.  "
        "``app`` must be one of ``snipeit``, ``grocy``, or ``spoolman`` — an "
        "unsupported value returns 422.  "
        "Returns 404 ProblemDetail when the entity does not exist in the "
        "integration's backend.  "
        "The ``url`` field is the deep-link to the entity under the integration's "
        "public web address (``integrations.<app>.web_url``); it is ``null`` while no web "
        "address is set."
    ),
)
async def lookup(
    app: AppLiteral,
    entity_id: Annotated[str, Path(max_length=LOOKUP_IDENTIFIER_MAX)],
    request: Request,
    _auth: ReadAuthDep,
) -> LookupResult:
    """Resolve ``entity_id`` via the integration named ``app``."""
    # AppLookupNotFoundError propagates to the global handler → 404 ProblemDetail.
    data = await answered(_lookup_service.lookup(app, entity_id))
    result = _label_data_to_result(app, entity_id, data)
    return result.model_copy(update={"url": _public_link(app, data.qr_payload, request)})


@router.get(
    "/grocy/batteries/{battery_id}",
    response_model=GrocyBatteryResult,
    responses=_ERROR_RESPONSES,
    summary="Read a Grocy battery",
    description=(
        "Name, description, last and next charging and the number of charge cycles of one Grocy "
        "battery, for the page a scanned battery code opens.  Same access and errors as the "
        "product lookup: 404 when Grocy has no such battery, 503 when Grocy is not set up, "
        "502 when it fails."
    ),
)
async def grocy_battery(
    battery_id: GrocyIdPath, request: Request, _auth: ReadAuthDep
) -> GrocyBatteryResult:
    found = await answered(_lookup_service.grocy_battery(battery_id))
    return found.model_copy(update={"url": _public_link("grocy", found.url, request)})


@router.get(
    "/grocy/chores/{chore_id}",
    response_model=GrocyChoreResult,
    responses=_ERROR_RESPONSES,
    summary="Read a Grocy chore",
    description=(
        "Name, description, last and next execution and the assigned user of one Grocy chore, "
        "for the page a scanned chore code opens.  Same access and errors as the product lookup: "
        "404 when Grocy has no such chore, 503 when Grocy is not set up, 502 when it fails."
    ),
)
async def grocy_chore(
    chore_id: GrocyIdPath, request: Request, _auth: ReadAuthDep
) -> GrocyChoreResult:
    found = await answered(_lookup_service.grocy_chore(chore_id))
    return found.model_copy(update={"url": _public_link("grocy", found.url, request)})
