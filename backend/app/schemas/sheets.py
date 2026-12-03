# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Pydantic schemas of the sheet archive API (spec 15): sheet types and sheets.

Lengths are millimetres with at most two decimals (D16); the services store hundredths.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_serializer, model_validator

from app.schemas._datetime import serialize_datetime_utc
from app.sheets.exchange import (
    MAX_STRIPS,
    MAX_ZONES,
    GeometryMm,
    PreprintZoneMm,
    StripMm,
)
from app.sheets.limits import PURGE_LIMIT_MAX
from app.sheets.naming import KEY_PATTERN, PREFIX_PATTERN
from app.sheets.text import check_http_url

__all__ = [
    "BackingDesignCreate",
    "BackingDesignPatch",
    "BackingDesignRead",
    "CatalogEntryDetail",
    "CatalogEntryRead",
    "CatalogPage",
    "CatalogWriteRead",
    "CellHitRead",
    "CellNumbers",
    "CellRead",
    "DeleteUnusedRequest",
    "DeleteUnusedResult",
    "GeometryMm",
    "IdPlacementRow",
    "ImportResponse",
    "InstallRequest",
    "MarginBandsMm",
    "MarginCheckRead",
    "MarginRectMm",
    "MarkRequest",
    "MarkedCellIn",
    "NextCode",
    "PageJobQueued",
    "PreprintPresetCreate",
    "PreprintPresetPatch",
    "PreprintPresetRead",
    "PreprintZoneMm",
    "ResolveRequest",
    "SheetBackPrint",
    "SheetCreate",
    "SheetCreated",
    "SheetRead",
    "SheetSummary",
    "SheetTypeCreate",
    "SheetTypeDetail",
    "SheetTypePatch",
    "SheetTypeRead",
    "VersionCreate",
    "VersionRead",
]

_Key = Annotated[str, Field(max_length=64, pattern=KEY_PATTERN.pattern)]
_Prefix = Annotated[str, Field(max_length=10, pattern=PREFIX_PATTERN.pattern)]
_Code = Annotated[str, Field(min_length=1, max_length=40)]
_PRODUCT_CODES_MAX = 50  # the export document's limit
_Url = Annotated[str, Field(max_length=500), AfterValidator(check_http_url)]


class _Body(BaseModel):
    """Request bodies refuse fields they do not know."""

    model_config = ConfigDict(extra="forbid")


def _utc(dt: datetime | None, info: Any) -> str | None:
    return None if dt is None else serialize_datetime_utc(dt, info)


class VersionRead(BaseModel):
    version: int
    geometry: GeometryMm
    geometry_hash: str
    change_note: str | None
    created_at: datetime
    sheets: int = Field(description="Sheets of any state pinned to this version.")

    @field_serializer("created_at")
    def _ser_created(self, dt: datetime, info: Any) -> str | None:
        return _utc(dt, info)


class FieldChange(BaseModel):
    old: float | int | str | None
    new: float | int | str | None


class VersionHistoryRead(VersionRead):
    """A version in the type's version list, with what changed against the version before it."""

    created_by: str | None
    changed_fields: dict[str, FieldChange] = Field(
        description=(
            "Geometry fields (mm, as in `geometry`) that differ from the previous version, "
            "old → new; empty for version 1."
        )
    )
    restorable: bool = Field(
        description=(
            "`POST …/versions/{n}/restore` is possible: an older version whose geometry differs "
            "from the newest, and no sheet is pinned to a newer one."
        )
    )


class BackingDesignRead(BaseModel):
    """A backing design: the vendor print on the back of a liner and its free strips."""

    key: str
    name: str
    page_size: Literal["A4", "Letter"]
    strips: list[StripMm] = Field(
        description=(
            "Free strips on the back of the liner in mm, viewed on the liner with the sheet's "
            "top at the top after turning it over along the long edge."
        )
    )
    origin: Literal["seed", "custom", "imported"]
    types_in_use: int = Field(description="Sheet types that point to this design.")


class BackingDesignCreate(_Body):
    key: _Key
    name: Annotated[str, Field(min_length=1, max_length=200)]
    page_size: Literal["A4", "Letter"]
    strips: list[StripMm] = Field(default=[], max_length=MAX_STRIPS)


class BackingDesignPatch(_Body):
    """Only the fields the client sends change; the page size of a design is fixed."""

    name: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    strips: Annotated[list[StripMm], Field(max_length=MAX_STRIPS)] | None = None


class PreprintPresetRead(BaseModel):
    """A preprint preset: the vendor print on the front of a sheet, where nothing is printed."""

    key: str
    name: str
    page_size: Literal["A4", "Letter"]
    zones: list[PreprintZoneMm] = Field(
        description="Keep-out zones on the front of the sheet in mm, from the page's top left."
    )
    origin: Literal["seed", "custom", "imported"]
    types_in_use: int = Field(description="Sheet types that link this preset.")


_Zones = Annotated[list[PreprintZoneMm], Field(max_length=MAX_ZONES)]


class PreprintPresetCreate(_Body):
    key: _Key
    name: Annotated[str, Field(min_length=1, max_length=200)]
    page_size: Literal["A4", "Letter"]
    zones: _Zones = []


class PreprintPresetPatch(_Body):
    """Only the fields the client sends change; the page size of a preset is fixed."""

    name: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    zones: _Zones | None = None


MarginBandRule = Literal["auto", "top", "bottom", "left", "right"]
MarginAlign = Literal["start", "end"]
_OffsetMm = Annotated[float, Field(ge=0, le=1000, allow_inf_nan=False)]


class MarginRectMm(BaseModel):
    """The rectangle the margin sheet code takes on the page, in mm from its top left (#246)."""

    x_mm: float
    y_mm: float
    w_mm: float
    h_mm: float
    content: Literal["qr_code_type", "qr_code", "code"] = Field(
        description=(
            "What is drawn: QR, code and type; QR and code; or the text alone (`code`: the code "
            "first, the type as far as it fits)."
        )
    )


class IdPlacementRow(BaseModel):
    """Whether and where the margin sheet code of a type fits one page printer (#246, #326)."""

    printer_id: UUID
    printer_name: str
    tray: str = Field(description="The tray evaluated: the printer's default or `tray`.")
    fits: bool
    band: Literal["top", "bottom", "right", "left"] | None
    offset_mm: float | None = Field(
        description="Distance of the code's start from the grid's start along its band."
    )
    x_mm: float | None = Field(
        default=None, description="Left edge of the code's rectangle, from the page's left."
    )
    y_mm: float | None = Field(
        default=None, description="Top edge of the code's rectangle, from the page's top."
    )
    w_mm: float | None = Field(description="Width of the code's rectangle on the page.")
    h_mm: float | None = Field(description="Height of the code's rectangle on the page.")
    content: Literal["qr_code_type", "qr_code", "code"] | None
    reason: (
        Literal["outside_printable", "overlaps_preprint", "too_small", "no_margin_band"] | None
    ) = Field(description="Why it does not fit, when `fits` is false.")


_TypePlacement = Literal["auto", "margin", "back_side", "cell"]
UsageState = Literal["in_use", "used_before", "unused"]
_IdCell = Annotated[int, Field(ge=1, le=10000)]


class FacetCount(BaseModel):
    value: str
    count: int


class SheetTypeFacets(BaseModel):
    vendors: list[FacetCount] = Field(description="Sorted case-insensitively.")
    page_sizes: list[FacetCount]


class SheetTypeRead(BaseModel):
    key: str
    prefix: str
    vendor: str | None
    product_codes: list[str]
    description: str | None
    allow_qr: bool
    verified: bool
    origin: Literal["seed", "custom", "imported"]
    source_name: str | None
    source_url: str | None
    source_url_shipped: bool = Field(
        description="True only for a seed type whose source URL is the one shipped with the hub."
    )
    notes: str | None
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime
    current_version: int
    geometry: GeometryMm = Field(description="Geometry of the current version.")
    hints: list[str] = Field(description="Advisory codes about the current geometry.")
    sheets_in_use: int = Field(
        description=(
            "Sheets of any state of this type (kept as it was). For what is left on them see "
            "`sheets_with_free_cells`, `free_labels`, `sheets_total`, `last_used_at` and "
            "`usage_state`."
        )
    )
    id_placement: _TypePlacement = Field(
        description=(
            "Where the sheet code of a new sheet goes. `auto` resolves to `margin` or "
            "`back_side` (see `id_placement_resolved`)."
        )
    )
    id_cell: int | None = Field(description="The preferred cell of a `cell` sheet's code.")
    id_placement_resolved: Literal["margin", "back_side", "cell"] = Field(
        description=(
            "`id_placement` resolved without a printer: `auto` is `margin` when a margin band "
            "of 4 mm fits with the assumed 5 mm hardware margin, otherwise `back_side`."
        )
    )
    id_placement_auto: Literal["margin", "back_side"] = Field(
        description=(
            "What `auto` resolves to for this type, whatever `id_placement` is set to: `margin` "
            "when a margin band can hold the code, otherwise `back_side`."
        )
    )
    backing_design: BackingDesignRead | None = Field(
        description="The vendor print on the back of the liner; `null` for a plain liner."
    )
    id_margin_band: MarginBandRule = Field(
        default="auto",
        description="The band of the margin sheet code; `auto` lets the hub choose.",
    )
    id_margin_align: MarginAlign = Field(
        default="start",
        description="The end of the band the code starts from: `start` is left (or top).",
    )
    id_margin_offset_mm: float = Field(
        default=0.0, description="Distance of the code's start from that end of the grid."
    )
    preprint_zones: list[PreprintZoneMm] = Field(
        default=[], description="The type's own keep-out zones on the front of the sheet."
    )
    preprint_preset: PreprintPresetRead | None = Field(
        default=None, description="A linked preprint preset; its zones count as well."
    )
    catalog_key: str | None = Field(
        default=None,
        description="The catalog entry this type was installed from; `null` when it is not one.",
    )
    catalog_revision: int | None = Field(
        default=None, description="The catalog revision installed; `null` without `catalog_key`."
    )
    update_available: bool = Field(
        default=False,
        description=(
            "The catalog has a higher revision and the type was not edited here: "
            "`POST /api/v1/sheet-types/{key}/catalog-update` applies it."
        ),
    )
    catalog_newer: bool = Field(
        default=False,
        description="The catalog has a higher revision, but the type was edited here.",
    )
    catalog_missing: bool = Field(
        default=False, description="The type came from the catalog; the image no longer has it."
    )
    sheets_with_free_cells: int = Field(
        default=0, description="Active sheets of this type with at least one free cell."
    )
    free_labels: int = Field(default=0, description="Free cells on those sheets.")
    sheets_total: int = Field(
        default=0, description="Sheets of this type in any state; purged sheets are not counted."
    )
    last_used_at: datetime | None = Field(
        default=None, description="When a sheet of this type was last used."
    )
    usage_state: UsageState = Field(
        default="unused",
        description=(
            "`in_use`: a sheet has free cells; `used_before`: sheets exist, none with free "
            "cells; `unused`: no sheets (the type can be deleted)."
        ),
    )

    @field_serializer("last_used_at")
    def _ser_last_used(self, dt: datetime | None, info: Any) -> str | None:
        return _utc(dt, info)

    @field_serializer("archived_at", "created_at", "updated_at")
    def _ser_dt(self, dt: datetime | None, info: Any) -> str | None:
        return _utc(dt, info)


class SheetTypeDetail(SheetTypeRead):
    versions: list[VersionRead]


class CatalogWriteRead(SheetTypeRead):
    """The answer of a catalog install or update."""

    also_updated: list[str] = Field(
        default=[],
        description=(
            "Other sheet types updated in the same transaction because they share the backing "
            "design the write changed (each to its own newest catalog entry)."
        ),
    )


class CatalogEntryRead(BaseModel):
    """One entry of the catalog that ships in the image (ADR 0060, spec 6.1.2)."""

    key: str
    vendor: str | None
    product_codes: list[str]
    page_size: Literal["A4", "Letter"]
    cols: int
    rows: int
    label_w_mm: float
    label_h_mm: float
    verified: bool = Field(description="Checked on paper by the maintainer (`verified_on`).")
    verified_on: date | None
    evidence: str | None
    source_name: str | None
    source_url: str | None
    revision: int = Field(description="The entry's catalog revision, from 1.")
    geometry_hash: str
    installed: bool = Field(
        description="A type with this key, or installed from this entry, exists here."
    )
    update_available: bool = Field(
        description="The type installed from this entry is unedited and an older revision."
    )
    catalog_newer: bool = Field(
        description="The type installed from this entry was edited and is an older revision."
    )


class CatalogEntryDetail(CatalogEntryRead):
    prefix: str
    description: str | None
    notes: str | None
    allow_qr: bool
    geometry: GeometryMm = Field(description="The entry's geometry (for the grid preview).")


class CatalogPage(BaseModel):
    items: list[CatalogEntryRead]
    total: int = Field(description="Entries matching every filter (before `limit`/`offset`).")
    facets: SheetTypeFacets = Field(
        description="Vendor and page-size counts under every filter except `vendor`."
    )


class InstallRequest(_Body):
    as_new_key: _Key | None = Field(
        default=None,
        description=(
            "Install under this key instead: the type is then `imported`, without catalog "
            "provenance."
        ),
    )
    prefix: _Prefix | None = Field(
        default=None, description="The sheet code prefix; left out: the entry's."
    )


class DeleteUnusedRequest(_Body):
    keys: Annotated[list[_Key], Field(min_length=1, max_length=500)]


class DeleteUnusedResult(BaseModel):
    deleted: list[str]


class SheetTypeCreate(_Body):
    key: _Key
    prefix: _Prefix
    vendor: Annotated[str, Field(max_length=200)] | None = None
    product_codes: Annotated[list[_Code], Field(max_length=_PRODUCT_CODES_MAX)] = []
    description: Annotated[str, Field(max_length=200)] | None = None
    allow_qr: bool | None = Field(
        default=None, description="Left out: true when the shorter label side is at least 10 mm."
    )
    verified: bool = False
    source_name: Annotated[str, Field(max_length=200)] | None = None
    source_url: _Url | None = None
    notes: Annotated[str, Field(max_length=2000)] | None = None
    geometry: GeometryMm


_PATCH_NOT_NULLABLE = (
    "prefix",
    "product_codes",
    "allow_qr",
    "verified",
    "id_placement",
    "id_margin_band",
    "id_margin_align",
    "id_margin_offset_mm",
    "preprint_zones",
)


def _patch_schema(schema: dict[str, Any]) -> None:
    """Describe omission without ``null`` for the fields the endpoint refuses to clear."""
    for name in _PATCH_NOT_NULLABLE:
        prop = schema["properties"][name]
        options = [o for o in prop.pop("anyOf") if o.get("type") != "null"]
        prop.update(options[0])


class SheetTypePatch(_Body):
    """Only the fields the client sends change. ``null`` clears a nullable field."""

    model_config = ConfigDict(extra="forbid", json_schema_extra=_patch_schema)

    prefix: _Prefix | None = None
    vendor: Annotated[str, Field(max_length=200)] | None = None
    product_codes: Annotated[list[_Code], Field(max_length=_PRODUCT_CODES_MAX)] | None = None
    description: Annotated[str, Field(max_length=200)] | None = None
    allow_qr: bool | None = None
    verified: bool | None = None
    source_name: Annotated[str, Field(max_length=200)] | None = None
    source_url: _Url | None = None
    notes: Annotated[str, Field(max_length=2000)] | None = None
    id_placement: _TypePlacement | None = None
    id_cell: _IdCell | None = Field(
        default=None, description="Checked against the current version's cell count."
    )
    backing_design: _Key | None = Field(
        default=None, description="Key of a backing design; `null` clears it (plain liner)."
    )
    id_margin_band: MarginBandRule | None = Field(
        default=None,
        description="A named band is a rule: without room there the page carries no margin code.",
    )
    id_margin_align: MarginAlign | None = None
    id_margin_offset_mm: _OffsetMm | None = Field(
        default=None, description="In mm, two decimals at most; checked against the sheet."
    )
    preprint_zones: _Zones | None = Field(
        default=None,
        description="Replaces the type's own zones; each lies on the page and off every cell.",
    )
    preprint_preset: _Key | None = Field(
        default=None, description="Key of a preprint preset; `null` unlinks it."
    )


class VersionCreate(_Body):
    geometry: GeometryMm
    change_note: str = Field(min_length=1, max_length=500)


_PITCH_MM = Field(default=None, gt=0, le=1000, description="Millimetres, two decimals.")
_MARGIN_MM = Field(default=None, ge=0, le=1000, description="Millimetres, two decimals.")


class VersionFromSuggestion(_Body):
    """The values of a geometry suggestion an admin applies (design 7.4); at least one."""

    run_id: UUID = Field(description="The check print the suggestion came from.")
    pitch_x_mm: float | None = _PITCH_MM
    pitch_y_mm: float | None = _PITCH_MM
    margin_left_mm: float | None = _MARGIN_MM
    margin_top_mm: float | None = _MARGIN_MM

    @model_validator(mode="after")
    def _one_value(self) -> VersionFromSuggestion:
        if all(
            v is None
            for v in (self.pitch_x_mm, self.pitch_y_mm, self.margin_left_mm, self.margin_top_mm)
        ):
            raise ValueError("needs pitch_x_mm, pitch_y_mm, margin_left_mm or margin_top_mm")
        return self


class ImportResponse(BaseModel):
    outcome: Literal["created", "unchanged", "version_added", "created_as_new_key"]
    key: str
    version: int


# --- sheets --------------------------------------------------------------------------------

MAX_CELLS = 400  # cols x rows <= 400 (OC-7)
_Purpose = Annotated[str, Field(max_length=120, description="Plain text, at most 120 characters.")]
_CellNo = Annotated[int, Field(ge=1)]


class MarkedCellIn(_Body):
    cell: _CellNo
    purpose: _Purpose | None = Field(
        default=None, description="Left out or empty: the cell reads `marked by hand`."
    )


class MarkRequest(_Body):
    cells: list[MarkedCellIn] = Field(min_length=1, max_length=MAX_CELLS)


class CellNumbers(_Body):
    cells: list[_CellNo] = Field(min_length=1, max_length=MAX_CELLS)


class ResolveRequest(CellNumbers):
    outcome: Literal["printed", "not_printed"]


class ResolveAllRequest(_Body):
    outcome: Literal["printed", "not_printed"]
    expected_count: int | None = Field(
        default=None,
        ge=1,
        le=100_000,
        description=(
            "The number of unconfirmed cells the caller saw. When the sheet has a different "
            "number now, nothing is settled (409 unconfirmed_count_changed)."
        ),
    )
    expected_cells: list[_CellNo] | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_CELLS,
        description=(
            "The unconfirmed cells the caller showed, in any order. When the sheet's unconfirmed "
            "cells are not exactly these now, also with the same number, nothing is settled "
            "(409 unconfirmed_count_changed)."
        ),
    )


def _drop_default(schema: dict[str, Any]) -> None:
    schema.pop("default", None)


class SheetCreate(_Body):
    type: Annotated[str, Field(max_length=64, pattern=KEY_PATTERN.pattern)]
    version: int | None = Field(
        default=None, ge=1, le=1_000_000, description="Left out: the current version."
    )
    id_placement: Literal["cell", "margin", "manual", "back_side"] = Field(
        default="margin",
        # Optional in the generated client (266-06): openapi-typescript makes a field with a
        # default required, so the default is stated in the description instead of the schema.
        json_schema_extra=_drop_default,
        description=(
            "Where the sheet ID goes. `margin` (the default) and `manual` only store the sheet; "
            "the margin ID is printed by the first job that prints onto it. `cell` needs a page "
            "printer: it reserves a cell for the ID label (`id_cell`, else the type's, while it "
            "is free; otherwise the first free one) and queues an ID-only job (`job_id` in the "
            "response). `back_side` needs a page printer too: it queues the job that prints the "
            "code on the back of the liner; the code counts as printed only after "
            "`POST /api/v1/sheets/{code}/back-side/confirm`."
        ),
    )
    id_cell: Annotated[int, Field(ge=1, le=10000)] | None = Field(
        default=None,
        description=(
            "`cell` only: the preferred cell of the ID label; left out, the sheet type's. A "
            "cell that is taken or outside the sheet falls back to the first free one."
        ),
    )
    printer: Annotated[str, Field(min_length=1, max_length=100)] | None = Field(
        default=None,
        description=(
            "Printer slug or UUID, an enabled page printer the credentials may use. Required "
            "for `cell` and `back_side`, and for every placement with credentials restricted to "
            "printers (`allowed_printer_ids`); for `margin` and `manual` it is only checked."
        ),
    )
    tray: Annotated[str, Field(min_length=1, max_length=100)] | None = Field(
        default=None, description="Tray of the ID-only job; left out: the printer's default."
    )
    used_cells: list[MarkedCellIn] = Field(default=[], max_length=MAX_CELLS)
    note: Annotated[str, Field(max_length=500)] | None = None


class CellSummary(BaseModel):
    """What a used cell shows in the grid without a render (#248): its first line and how it is
    drawn. The full label is ``GET /api/v1/sheets/{code}/cells/{n}``."""

    first_line: str = Field(
        description="The first line the label draws (primary id, else title); never a QR code."
    )
    content_type: str = Field(description="The content type the cell draws (already mapped).")


class CellRead(BaseModel):
    cell: int
    state: Literal["reserved", "used", "unconfirmed"]
    source: str
    purpose: str | None
    ref: str | None
    marked_by_hand: bool
    is_id_cell: bool = Field(
        description=(
            "Whether the cell holds the sheet's ID label (the hub fills it). Set by the hub; "
            "do not infer it from `source`."
        )
    )
    job_id: UUID | None = Field(
        description=(
            "The job that reserved or printed the cell, `null` for a cell marked by hand. It "
            "is a pointer, not a grant: `GET /api/v1/jobs/{id}` answers `404` for a key whose "
            "`allowed_printer_ids` do not hold the job's printer, and for a job another plain "
            "key submitted, exactly like an unknown job."
        )
    )
    updated_at: datetime
    printed_at: datetime | None = Field(
        default=None,
        description=(
            "When a print turned the cell `used` (the job's end, or the resolve by hand); "
            "`null` for a hand mark, a cell not printed yet and every cell printed before 1.8.0."
        ),
    )
    summary: CellSummary | None = Field(
        default=None,
        description=(
            "The stored label in short (#248); `null` when none is recorded (a hand mark, the "
            "sheet ID label, a cell printed before 1.8.0)."
        ),
    )

    @field_serializer("updated_at", "printed_at")
    def _ser_updated(self, dt: datetime | None, info: Any) -> str | None:
        return _utc(dt, info)


class CellLabel(BaseModel):
    """The label the hub stored for a cell when it reserved it (#248): what was printed there."""

    source: str
    ref: str | None
    purpose: str | None
    content_type: str = Field(description="The content type the cell draws (already mapped).")
    label_data: dict[str, Any] = Field(
        description=(
            "The whole label data the job drew, `items` and `swatch` included. For a caller "
            "that is not an admin every `qr_payload` is in its public form or `null` (ADR 0033)."
        )
    )
    layout: dict[str, Any] = Field(
        description="`requested_content_type` and whether it was `mapped` for the sheet type."
    )


class CellLabelRead(BaseModel):
    """``GET /api/v1/sheets/{code}/cells/{n}`` (#248)."""

    cell: int
    state: Literal["free", "reserved", "used", "unconfirmed"]
    recorded: bool = Field(
        description="Whether a label is stored: `false` shows "
        '"not recorded", "marked by hand" or "sheet code".'
    )
    label: CellLabel | None
    marked_by_hand: bool
    is_id_cell: bool
    printed_at: datetime | None
    url: str | None = Field(
        description=(
            "The item in its integration, built from the integration's web address (#247); "
            "`null` without one, and for a label that is not an integration item."
        )
    )

    @field_serializer("printed_at")
    def _ser_printed(self, dt: datetime | None, info: Any) -> str | None:
        return _utc(dt, info)


class PurgeRequest(_Body):
    """``POST /api/v1/sheets/purge`` (#204, S5): a dry run unless ``dry_run`` is false."""

    older_than_days: int = Field(
        ge=1,
        le=36500,
        description="Purge sheets discarded more than this many days ago.",
    )
    dry_run: bool = Field(
        default=True,
        description="List the sheets that would be purged and delete nothing (the default).",
    )
    limit: int = Field(
        default=PURGE_LIMIT_MAX,
        ge=1,
        le=PURGE_LIMIT_MAX,
        description="At most this many sheets per call, oldest discard first.",
    )
    codes: (
        Annotated[
            list[Annotated[str, Field(min_length=1, max_length=64)]],
            Field(min_length=1, max_length=PURGE_LIMIT_MAX),
        ]
        | None
    ) = Field(
        default=None,
        description=(
            "Only these sheets, as a dry run listed them: each is purged only while it still "
            "matches (discarded more than `older_than_days` ago); every other code is answered "
            "in `skipped`. Without it, the oldest matching sheets are purged. At most `limit` "
            "different codes, else the request is refused (422)."
        ),
    )

    @model_validator(mode="after")
    def _codes_within_limit(self) -> PurgeRequest:
        # Codes beyond ``limit`` would be neither purged nor listed in ``skipped`` (re-review T3).
        if self.codes is not None and len(set(self.codes)) > self.limit:
            raise ValueError("codes: more different codes than limit")
        return self


class PurgeSkip(BaseModel):
    code: str
    reason: Literal["not_found", "not_discarded", "discarded_recently"] = Field(
        description=(
            "`not_found`: no such sheet (or purged meanwhile); `not_discarded`: the sheet is "
            "active; `discarded_recently`: discarded less than `older_than_days` ago."
        )
    )


class PurgeResult(BaseModel):
    codes: list[str] = Field(
        description="The purged sheets (or, in a dry run, those that would be), oldest first."
    )
    dry_run: bool
    more: bool = Field(description="Further sheets match: call again to purge them.")
    skipped: list[PurgeSkip] = Field(
        default_factory=list,
        description="The named `codes` that were not purged, in the order given, with why.",
    )


class SheetSummary(BaseModel):
    code: str
    type_key: str
    type_label: str
    version: int
    label_w: float
    label_h: float
    total: int
    used: int
    reserved: int
    unconfirmed: int
    free: int
    state: Literal["active", "discarded"]
    last_used_at: datetime | None
    back_side_missing: bool = Field(
        description=(
            "An active sheet whose wanted code on the back of the liner is not confirmed yet: "
            "`id_placement` `back_side` with `id_printed` false, or an extra code on the back "
            "that is `pending` (`back_side_state`). A sheet that never asked for a code on the "
            "back misses nothing."
        ),
    )

    @field_serializer("last_used_at")
    def _ser_last_used(self, dt: datetime | None, info: Any) -> str | None:
        return _utc(dt, info)


class SheetRead(SheetSummary):
    id_placement: Literal["cell", "margin", "manual", "back_side"]
    id_printed: bool
    back_side_state: Literal["pending", "confirmed"] | None = Field(
        description=(
            "An extra code on the back of a sheet whose code is elsewhere: `pending` "
            "(queued, not confirmed), `confirmed`, or `null` (never asked for). Always `null` "
            "for a `back_side` sheet, which uses `id_printed`."
        ),
    )
    feed_mark_printed: bool = Field(
        description="Whether the feed-direction mark has been printed on this sheet."
    )
    note: str | None
    geometry: GeometryMm = Field(description="Geometry of the version the sheet is pinned to.")
    cells: list[CellRead] = Field(description="Every cell that is not free, by cell number.")
    discarded_at: datetime | None

    @field_serializer("discarded_at")
    def _ser_discarded(self, dt: datetime | None, info: Any) -> str | None:
        return _utc(dt, info)


class SheetBackPrint(_Body):
    """The printer and tray of a back-side job."""

    printer: Annotated[str, Field(min_length=1, max_length=100)] = Field(
        description="Printer slug or UUID (a page printer)."
    )
    tray: Annotated[str, Field(min_length=1, max_length=100)] | None = Field(
        default=None, description="Tray of the job; left out: the printer's default."
    )


class PageJobQueued(BaseModel):
    job_id: UUID


class SheetCreated(SheetRead):
    """The response of ``POST /api/v1/sheets``: the sheet and the ID-only job of a cell sheet."""

    job_id: UUID | None = Field(
        description="The queued ID-only job (`id_placement` `cell`); otherwise `null`."
    )


class MarginBandsMm(BaseModel):
    top: float
    bottom: float
    right: float
    left: float


class MarginCheckRead(BaseModel):
    """Whether, where and how the margin ID and the feed mark fit a sheet type on a printer."""

    bands_mm: MarginBandsMm = Field(
        description="Room of each margin band in mm, uncapped; negative if there is none."
    )
    band: Literal["top", "bottom", "right", "left"] | None = Field(
        description="The band the margin ID goes into, or `null`."
    )
    corner: Literal["top_left", "top_right", "bottom_left"] | None
    usable_mm: float | None = Field(description="Depth of the chosen band that is drawn (capped).")
    qr: bool = Field(description="Whether a QR is drawn next to the margin text.")
    printable: bool = Field(description="Whether the margin ID fits somewhere at all.")
    reason: str | None = Field(description="Why not, when `printable` is false.")
    feed_mark: bool = Field(
        description="Whether the feed-direction mark prints, in the hub's current language."
    )
    default_placement: Literal["margin", "back_side", "cell"] = Field(
        description=(
            "Where the sheet code of a new sheet of the type goes on this printer: the type's "
            "setting, `auto` resolved by `printable`."
        )
    )
    rect: MarginRectMm | None = Field(
        default=None, description="The rectangle the margin code takes, or `null`."
    )
    feed_mark_end: Literal["top_right", "top_left", "bottom"] | None = Field(
        default=None,
        description=(
            "Where the feed mark goes: the top band's `top_right` or `top_left` end, or `bottom`, "
            "a free place in the bottom band, clear of the preprinted areas; `null` if it is not "
            "printed."
        ),
    )
    feed_mark_reason: Literal["no_free_place"] | None = Field(
        default=None,
        description=(
            "`no_free_place`: the top band has room, but no end free of zones and code, and the "
            "bottom band has no free gap either."
        ),
    )


class NextCode(BaseModel):
    code: str
    hint: Literal["probable"] = Field(description="A hint, not a reservation (spec 10.1).")


class CellHitRead(BaseModel):
    code: str
    cell: int
    state: Literal["reserved", "used", "unconfirmed"]
    purpose: str | None
    updated_at: datetime

    @field_serializer("updated_at")
    def _ser_hit_updated(self, dt: datetime, info: Any) -> str | None:
        return _utc(dt, info)
