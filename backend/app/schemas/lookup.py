# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""API schema for the lookup endpoint (Phase 6a Task 4).

``LookupResult`` is the JSON-serialisable view of what ``AppLookupService``
returns.  It wraps ``LabelData`` (the internal domain object) by projecting its
fields into a stable REST shape — callers see ``app``, ``id``, ``name``,
``url`` (external deep-link), and ``extra`` for integration-specific extras.

Keeping this as a separate schema (rather than exposing ``LabelData`` directly)
means we can evolve the internal ``LabelData`` shape without changing the
public API contract.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class LookupResult(BaseModel):
    """REST view of a resolved integration entity."""

    model_config = ConfigDict(frozen=True)

    app: Literal["snipeit", "grocy", "spoolman"] = Field(
        description="Integration app that resolved this entity",
    )
    id: str = Field(
        description="The entity identifier as supplied by the caller",
    )
    name: str | None = Field(
        default=None,
        description="Human-readable display name of the entity",
    )
    url: str | None = Field(
        default=None,
        description=(
            "Deep-link URL to the entity in the integration's web UI "
            "(e.g. Snipe-IT asset page, Grocy product page, Spoolman spool page)"
        ),
    )
    extra: dict[str, object] = Field(
        default_factory=dict,
        description=(
            "Integration-specific extras not covered by the core fields. "
            "Contents vary by app — see each integration's plugin docs."
        ),
    )


#: Most items one page of a listing or search answers.
LOOKUP_PAGE_SIZE_MAX = 100
#: Longest search text the listing takes.
LOOKUP_QUERY_MAX = 200


class LookupHit(BaseModel):
    """One item of a listing or search (#242, #383): enough to recognise and pick it.

    ``id`` is ready for ``GET /api/v1/lookup/{app}/{id}`` and for the batch print. The texts
    come from the integration and are cut like a label's text; there is no link to the
    integration here, the item view has it.
    """

    model_config = ConfigDict(frozen=True)

    id: str = Field(description="The identifier the item lookup and the batch print take")
    name: str = Field(description="The item's name, the same title its label carries")
    detail: str | None = Field(
        default=None,
        description="One line of context from the integration (for a spool: its material)",
    )
    location: str | None = Field(default=None, description="Where the item is, if the app knows")
    remaining_g: int | None = Field(
        default=None, description="Spools only: the filament left on the spool, in grams"
    )
    colors: list[str] = Field(
        default_factory=list,
        description="Spools only: the filament colours as RRGGBB codes (several: multi-colour)",
    )


class LookupPage(BaseModel):
    """One page of an integration's items, newest first (ADR 0046, #242, #383)."""

    model_config = ConfigDict(frozen=True)

    app: Literal["snipeit", "grocy", "spoolman"]
    items: list[LookupHit]
    page: int = Field(ge=1, description="The page asked for, from 1")
    page_size: int = Field(ge=1, le=LOOKUP_PAGE_SIZE_MAX)
    total: int = Field(ge=0, description="How many items match, over all pages")
    truncated: bool = Field(
        default=False,
        description=(
            "The search read only the newest items of a very large collection: older ones "
            "can match without being counted"
        ),
    )
