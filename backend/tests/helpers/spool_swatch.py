# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Shared fixtures of the spool label tests (#346): seeded sheet boxes and a rich spool."""

from __future__ import annotations

from functools import cache
from typing import Any

from app.schemas.spool_swatch import SpoolSwatch
from app.seed.sheet_seed import load_seed
from app.sheets.cell_render import content_box
from app.sheets.exchange import geometry_from_doc
from app.sheets.geometry import Geometry

SAMPLE_URL = "https://labels.example.org/spool/show/12"

L4737REV = "avery-zweckform-l4737rev"
Z6121 = "avery-zweckform-6121"


@cache
def seed_geometry(key: str) -> Geometry:
    for doc in load_seed().docs:
        if doc.type.key == key:
            return geometry_from_doc(doc.version.geometry)
    raise KeyError(key)


def seed_box(key: str) -> tuple[int, int]:
    """Content box (w, h) in hmm of the first cell of a seeded sheet type."""
    box = content_box(seed_geometry(key), 1)
    return box.w, box.h


def swatch(language: str = "en", **kw: Any) -> SpoolSwatch:
    base: dict[str, Any] = {
        "spool_id": 12,
        "language": language,
        "vendor": "TecBears",
        "title": "PETG",
        "color_name": "Orange",
        "color_hexes": ("FF5F00",),
    }
    base.update(kw)
    return SpoolSwatch.model_validate(base)


def every_row(language: str = "en", **kw: Any) -> SpoolSwatch:
    """A spool with every row and the footer filled (fictitious values)."""
    base: dict[str, Any] = {
        "nozzle_c": (210, 230),
        "bed_c": 60,
        "pressure_advance": 0.025,
        "flow_ratio": 0.96,
        "drying_c": 60,
        "drying_h": (6, 8),
        "spool_weight_g": 140,
        "net_weight_g": 1000,
        "location": "AMS slot 9",
        "diameter_mm": 1.75,
        "density_g_cm3": 1.24,
        "lot": "X-0001",
        "opened": "2026-11-03",
    }
    base.update(kw)
    return swatch(language, **base)
