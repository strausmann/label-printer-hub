# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Schemas for ``GET /api/v1/info`` and ``GET /api/v1/system/logs``."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class InfoAuth(BaseModel):
    model_config = ConfigDict(frozen=True)

    sso_configured: bool
    bootstrap_open: bool
    first_run: bool
    """No enabled, unexpired admin key exists yet: the sign-in page shows how to create the
    first one (newcomer walkthrough of 1.8.0-rc.1). One boolean for anonymous callers, no count
    and no names; ``bootstrap_open`` already says as much whenever a bootstrap key is set."""


class InfoIntegration(BaseModel):
    """Whether an integration is set up. Never carries a URL or a key."""

    model_config = ConfigDict(frozen=True)

    name: Literal["snipeit", "grocy", "spoolman"]
    configured: bool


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
