# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Printer capabilities: what a tape or page printer can do, from cached facts only."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.calibration.model import CalibrationRead
from app.schemas.printer import PRINT_CONFIRMATION_DOC, PrintConfirmationRead


class TapeResolution(BaseModel):
    x: int = Field(description="Dots per inch across the print head.")
    y: int = Field(description="Dots per inch along the tape.")


class PageResolution(BaseModel):
    max: int | None = Field(description="Highest resolution the printer reports; None if unknown.")
    supported: list[int] = Field(description="Every reported resolution in dpi, as reported.")


class TapeMedia(BaseModel):
    width_mm: int
    type: str | None = Field(
        description="Tape type; None while the status cache does not carry it."
    )
    printable_px: int
    printable_mm: float = Field(
        description="Width of the printed band in mm, two decimals: printable_px at the resolution "
        "the tape geometry is drawn for (180 dpi on P-touch, which a 360 dpi model prints scaled; "
        "the model's dpi on QL)."
    )


class PageSize(BaseModel):
    name: str
    width_mm: float
    height_mm: float


class HardwareMargins(BaseModel):
    top: float
    left: float
    bottom: float
    right: float


class PageMedia(BaseModel):
    page_sizes: list[PageSize]
    media_type_settable: bool
    media_types: list[str]
    hardware_margins_mm: HardwareMargins | None


class TrayLoadingRead(BaseModel):
    """How the tray takes paper (#350): set once by the guided test, changed by an admin."""

    print_side: Literal["up", "down"] = Field(
        description="The face that gets printed, as the sheet lies in the tray."
    )
    leading_edge: Literal["top", "bottom"] = Field(
        description="The edge of the printed image that lands at the sheet edge put in first."
    )


class TrayCapability(BaseModel):
    key: str
    label: str
    load_hint: str | None
    enabled: bool
    is_default: bool
    media: str | None = Field(description="Media the printer reports in this tray, if any.")
    calibration: CalibrationRead | None = Field(
        description="Stored calibration; None while the tray has none or is disabled."
    )
    loading: TrayLoadingRead | None = Field(
        default=None, description="How the tray takes paper; None while nobody has set it."
    )


class Capabilities(BaseModel):
    """Served from the status cache; the printer is never contacted."""

    kind: Literal["tape", "page"]
    resolution_dpi: TapeResolution | PageResolution
    media: TapeMedia | PageMedia | None = Field(
        description=(
            "None while nothing is known (page printer that never answered), when no tape "
            "is loaded, or when the loaded tape width has no geometry entry (tape)."
        )
    )
    trays: list[TrayCapability] | None = Field(description="Page printers only.")
    document_formats: list[str] | None = Field(description="Page printers only.")
    captured_at: datetime | None = Field(
        description=(
            "When the values were read. A page printer that went offline keeps the time of "
            "its last successful reading."
        )
    )
    print_confirmation: PrintConfirmationRead | None = Field(
        default=None,
        description="Tape printers only: " + PRINT_CONFIRMATION_DOC,
    )
    stale: bool = Field(
        default=False,
        description=(
            "True when the cached reading is older than the status bound or the printer is "
            "not polled: ``media`` is then null (unknown), ``captured_at`` stays so a client "
            "can show the age. Same rule as ``stale`` on the status endpoint."
        ),
    )
