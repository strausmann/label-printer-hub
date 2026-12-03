# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Schemas for ``GET /api/v1/info`` and ``GET /api/v1/system/logs``."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class InfoAuth(BaseModel):
    model_config = ConfigDict(frozen=True)

    sso_configured: bool
    bootstrap_open: bool
    first_run: bool = Field(
        description=(
            "True while no enabled, unexpired admin key exists. Public: it tells any caller "
            "whether the hub has a usable admin key (unlike bootstrap_open, which needs a "
            "bootstrap key to be set)."
        )
    )
    """No enabled, unexpired admin key exists: the sign-in page shows how to create the first
    one (newcomer walkthrough of 1.8.0-rc.1). One boolean, no count and no names. It is public
    and does disclose something ``bootstrap_open`` never did: whether the hub currently has a
    usable admin key, so an anonymous caller can tell that, for example, the last admin key
    expired. That grants nothing, since acting on it takes shell access to the hub's container."""


class InfoIntegration(BaseModel):
    """Whether an integration is set up. Never carries a URL or a key."""

    model_config = ConfigDict(frozen=True)

    name: Literal["snipeit", "grocy", "spoolman"]
    configured: bool
    #: The integration lists and searches its items (``GET /api/v1/lookup/{app}``, #242).
    searchable: bool = False


class Info(BaseModel):
    model_config = ConfigDict(frozen=True)

    version: str
    revision: str
    build_date: str
    license: str
    source_url: str
    default_language: Literal["en", "de"]
    display_name: str
    auth: InfoAuth
    features: dict[str, bool]
    integrations: list[InfoIntegration]


class LogEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    ts: datetime
    level: str
    logger: str
    message: str
