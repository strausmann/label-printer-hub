# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The printer models the hub has a driver for (#413, ADR 0004 amendment 2026-12-01).

Facts only, read from the drivers through ``ModelRegistry``: the admin form builds the display
name of a model from its own translated templates, so a new model is added in its driver alone.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.auth.dependencies import AuthContext
from app.auth.scope_deps import require_admin
from app.printer_models.registry import ModelRegistry
from app.schemas.capabilities import TapeResolution

router = APIRouter(prefix="/api/v1/printer-models", tags=["admin"])

AdminDep = Annotated[AuthContext, Depends(require_admin)]


class PrinterModelRead(BaseModel):
    """One registered printer-model driver."""

    model_id: str = Field(description="The model id a tape printer is stored with.")
    backend: Literal["ptouch", "brother_ql"] = Field(description="The driver a printer of it uses.")
    family: Literal["pt", "ql"] = Field(description="P-touch tape or QL roll.")
    tape_widths_mm: list[int] = Field(description="Widths of the tapes or rolls it takes, sorted.")
    max_tape_mm: int = Field(description="The widest tape or roll it takes.")
    has_cutter: bool
    half_cut_supported: bool = Field(
        description="The model has a half cutter; without one the hub always cuts fully."
    )
    default_model: bool = Field(
        description="A new printer of this backend starts with this model (one per backend)."
    )
    two_color: bool = Field(description="The model can print two colours (the hub prints one).")
    untested: bool = Field(
        description="Driven like a tested model, but nobody has printed on one with the hub yet."
    )
    dpi: TapeResolution


def _read(driver: Any) -> PrinterModelRead:
    widths = sorted({int(t.width_mm) for t in driver.supported_tapes})
    return PrinterModelRead(
        model_id=driver.model_id,
        backend=driver.backend,
        family=driver.family,
        tape_widths_mm=widths,
        max_tape_mm=max(widths),
        has_cutter=driver.has_cutter,
        half_cut_supported=driver.half_cut_supported,
        default_model=driver.default_model,
        two_color=driver.two_color,
        untested=driver.untested,
        dpi=TapeResolution(x=driver.dpi[0], y=driver.dpi[1]),
    )


@router.get(
    "",
    response_model=list[PrinterModelRead],
    summary="List the printer models the hub has a driver for",
    description=(
        "Every registered printer-model driver with its metadata, sorted by model id: what a "
        "tape printer can be created with. `untested` marks a model driven like a tested one "
        "that nobody has printed on yet."
    ),
)
async def list_printer_models(_auth: AdminDep) -> list[PrinterModelRead]:
    ModelRegistry.ensure_discovered()
    drivers = {(e if isinstance(e, type) else type(e)) for e in ModelRegistry.all()}
    return [_read(d) for d in sorted(drivers, key=lambda d: str(d.model_id))]
