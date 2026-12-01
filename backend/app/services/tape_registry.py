# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Lookup of Brother tape specifications by physical width + media type.

Phase 1i Sub-Task G: QL-Series endless (continuous-length) DK tapes added. #259: QL tapes are
looked up per model, from the driver's ``supported_tapes``.
Die-cut labels will be added once their byte-sequence reproducible fixtures
are in place — see docs/decisions/0004-plugin-architecture-for-printer-models.md.
"""

from __future__ import annotations

import dataclasses

from app.models.tape import TapeSpec
from app.printer_models.pt import PT_HS_2_1_TAPES, PT_TZE_TAPES
from app.printer_models.registry import ModelNotFoundError, ModelRegistry
from app.services.status_block import MediaType


class UnknownTapeError(Exception):
    """Raised when a (width_mm, media_type) combination has no registered spec."""


class TapeRegistry:
    @staticmethod
    def lookup_pt(width_mm: int, media_type: MediaType) -> TapeSpec:
        """Return the PT-Series tape spec for the given width + media type.

        Non-laminated TZe-N tapes share TZe laminated dimensions, so both
        MediaType.LAMINATED and MediaType.NON_LAMINATED resolve to the same
        PT_TZE_TAPES table. The returned spec always carries the queried
        media_type so callers see the media_type they asked for.
        """
        if media_type in (MediaType.LAMINATED, MediaType.NON_LAMINATED):
            table = PT_TZE_TAPES
        elif media_type == MediaType.HEAT_SHRINK_2_1:
            table = PT_HS_2_1_TAPES
        else:
            # MediaType.HEAT_SHRINK_3_1 and QL-Series types are intentionally
            # unregistered — add a new table and branch here when supported.
            raise UnknownTapeError(f"No PT-Series tape table for media_type={media_type.name}")

        for spec in table:
            if spec.width_mm == width_mm:
                if spec.media_type != media_type:
                    return dataclasses.replace(spec, media_type=media_type)
                return spec

        raise UnknownTapeError(
            f"No PT-Series tape spec for width={width_mm}mm, media={media_type.name}"
        )

    @staticmethod
    def lookup_ql(model_id: str, width_mm: int, media_type: MediaType) -> TapeSpec:
        """Return the tape spec of a QL model for the given width + media type (#259).

        The widths are the model's own (``supported_tapes`` of its driver, ADR 0004), not one
        table for the series: the QL-820NWB's 62 mm head cannot print a 102 mm roll. Only
        CONTINUOUS_LENGTH_TAPE (endless DK) is registered; die-cut follows later (#155). A model
        without a driver has no tapes.
        """
        if media_type != MediaType.CONTINUOUS_LENGTH_TAPE:
            raise UnknownTapeError(
                f"No QL-Series tape table for media_type={media_type.name} — "
                f"only CONTINUOUS_LENGTH_TAPE is supported in Phase 1i"
            )
        ModelRegistry.ensure_discovered()
        try:
            driver = ModelRegistry.find_by_model_id(model_id)
        except ModelNotFoundError as exc:
            raise UnknownTapeError(f"No QL tape table: no driver for model {model_id!r}") from exc
        tapes: tuple[TapeSpec, ...] = getattr(driver, "supported_tapes", ())
        for spec in tapes:
            if spec.width_mm == width_mm and spec.media_type == media_type:
                return spec

        raise UnknownTapeError(
            f"No QL-Series tape spec for width={width_mm}mm, media={media_type.name} on "
            f"{model_id}; supported widths: {sorted(t.width_mm for t in tapes)}"
        )
