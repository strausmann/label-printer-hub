# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Phase 1i Sub-Task G: QL-Series Printer-Model.

Naming follows pt.py (ADR 0004 — m2-Fix: ql.py, not ql_series.py).

Tape data sourced from:
  brother_ql.labels.ALL_LABELS — endless (continuous) DK labels.
  Brother QL-800/810W/820NWB Raster Command Reference v1.01.

Only endless (CONTINUOUS_LENGTH_TAPE) DK labels are registered here;
die-cut labels can be added in a future phase with their own MediaType entry.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, ClassVar, Literal, cast
from uuid import UUID, uuid4

from PIL import Image

from app.models.tape import TapeSpec
from app.printer_backends.base import PrinterBackend
from app.printer_backends.post_send import POST_SEND_SETTLE_S, check_after_send
from app.printer_models.base import PrinterModel
from app.printer_models.registry import ModelRegistry
from app.schemas.label_layout import LabelOrientation
from app.services.producers.tape_description import TapeDescription
from app.services.status_block import MediaType, StatusBlock

if TYPE_CHECKING:
    from app.services.tape_registry import TapeRegistry


# QL-Series DK continuous (endless) tape specs.
# dots_printable from brother_ql.labels.ALL_LABELS (brother-ql-next 0.12).
# bytes_per_raster: ceil(dots_printable / 8), rounded to the next byte.
# QL-Series does not use a fixed bytes_per_raster like PT; the value here is
# informational and used only for TapeSpec storage; the brother_ql library
# handles the actual raster encoding.
QL_DK_ENDLESS_TAPES: tuple[TapeSpec, ...] = (
    TapeSpec(
        width_mm=12,
        media_type=MediaType.CONTINUOUS_LENGTH_TAPE,
        print_area_pins=106,
        print_area_dots=106,
        bytes_per_raster=14,  # ceil(106/8) = 14
        min_length_mm=0,
        max_length_mm=30480,
        cutter_min_length_mm=0,
    ),
    TapeSpec(
        width_mm=29,
        media_type=MediaType.CONTINUOUS_LENGTH_TAPE,
        print_area_pins=306,
        print_area_dots=306,
        bytes_per_raster=39,  # ceil(306/8) = 39
        min_length_mm=0,
        max_length_mm=30480,
        cutter_min_length_mm=0,
    ),
    TapeSpec(
        width_mm=38,
        media_type=MediaType.CONTINUOUS_LENGTH_TAPE,
        print_area_pins=413,
        print_area_dots=413,
        bytes_per_raster=52,  # ceil(413/8) = 52
        min_length_mm=0,
        max_length_mm=30480,
        cutter_min_length_mm=0,
    ),
    TapeSpec(
        width_mm=50,
        media_type=MediaType.CONTINUOUS_LENGTH_TAPE,
        print_area_pins=554,
        print_area_dots=554,
        bytes_per_raster=70,  # ceil(554/8) = 70
        min_length_mm=0,
        max_length_mm=30480,
        cutter_min_length_mm=0,
    ),
    TapeSpec(
        width_mm=54,
        media_type=MediaType.CONTINUOUS_LENGTH_TAPE,
        print_area_pins=590,
        print_area_dots=590,
        bytes_per_raster=74,  # ceil(590/8) = 74
        min_length_mm=0,
        max_length_mm=30480,
        cutter_min_length_mm=0,
    ),
    TapeSpec(
        width_mm=62,
        media_type=MediaType.CONTINUOUS_LENGTH_TAPE,
        print_area_pins=696,
        print_area_dots=696,
        bytes_per_raster=87,  # ceil(696/8) = 87
        min_length_mm=0,
        max_length_mm=30480,
        cutter_min_length_mm=0,
    ),
)
"""The endless DK rolls of the QL-820NWB (62 mm head)."""

QL_DK_102_ENDLESS_TAPES: tuple[TapeSpec, ...] = (
    TapeSpec(
        width_mm=102,
        media_type=MediaType.CONTINUOUS_LENGTH_TAPE,
        print_area_pins=1164,  # brother_ql label "102": dots_printable (1164, 0) at 300 dpi
        print_area_dots=1164,
        bytes_per_raster=146,  # ceil(1164/8) = 146
        min_length_mm=0,
        max_length_mm=30480,
        cutter_min_length_mm=0,
    ),
)
"""The 102 mm endless DK roll, which only the wide QL models take (#259)."""

QL_DK_1110_ENDLESS_TAPES: tuple[TapeSpec, ...] = QL_DK_ENDLESS_TAPES + QL_DK_102_ENDLESS_TAPES
"""The endless DK rolls of the QL-1110NWB: the QL-820NWB's rolls plus 102 mm. It is the wide model
of the same family, so a 62 mm roll prints on it with the same 696 dots (brother_ql label ``"62"``;
the model's ``additional_offset_r`` centres it on the wider head). brother-ql-next 0.12 lists the
QL-1110NWB in no label's ``restricted_to_models``; nothing in the library reads that list.
Die-cut rolls are refused on every QL model (``media_type_mismatch``)."""


_ql_log = logging.getLogger(__name__)


class _QLDriverBase:
    """What every QL driver shares: status, queue printer, tape descriptions (#259).

    Implements PrinterModel structurally (duck-typed) and provides make_queue_printer() for the
    lifespan printer queue. Has no ``model_id``, so the registry scan never registers it; each
    model is a subclass with its own ids, head and tapes (ADR 0004: the driver is the only place a
    model is named).
    """

    model_id: ClassVar[str]
    pjl_signatures: ClassVar[list[str]]
    snmp_model_oid_value_substr: ClassVar[str]
    dpi: ClassVar[tuple[int, int]]
    print_head_pins: ClassVar[int]
    backend: ClassVar[Literal["ptouch", "brother_ql"]] = "brother_ql"
    family: ClassVar[Literal["pt", "ql"]] = "ql"
    supported_tapes: ClassVar[tuple[TapeSpec, ...]]
    has_cutter: ClassVar[bool] = True
    half_cut_supported: ClassVar[bool] = False  # the half cut is a P-touch feature
    default_model: ClassVar[bool] = False
    two_color: ClassVar[bool] = False
    untested: ClassVar[bool] = True

    def __init__(self, backend: PrinterBackend) -> None:
        self._backend = backend

    async def query_status(
        self,
        host: str,
        port: int = 9100,  # noqa: ARG002
        timeout_s: float = 5.0,  # noqa: ARG002
    ) -> StatusBlock:
        """Delegates to backend.query_status().

        If ``host`` is given and does not match the bound backend host, raise
        loudly so callers notice misconfigured driver/backend pairs (mirrors
        PTP750WDriver behaviour).
        """
        if host and host != self._backend.host:
            raise ValueError(
                f"Driver bound to backend.host={self._backend.host!r}; "
                f"got host={host!r}. Construct a new driver/backend pair instead."
            )
        return await self._backend.query_status()

    def width_to_pixels(self, tape_spec: TapeSpec) -> int:
        return int(tape_spec.print_area_pins)

    def build_print_job(
        self,
        image: Image.Image,
        tape_spec: TapeSpec,
        auto_cut: bool = True,
        high_resolution: bool = False,
    ) -> bytes:
        """Encoding is owned by BrotherQLBackend via the brother_ql library.

        build_print_job() raises loudly so unintended callers fail fast —
        the production path goes through backend.print_image() (mirrors
        PTP750WDriver pattern).
        """
        raise NotImplementedError(
            f"{type(self).__name__} delegates encoding to backend.print_image() via "
            "the brother_ql library. build_print_job() has no caller in Phase 1i."
        )

    def describe_tape(self, width_mm: int) -> TapeDescription:
        """Return a human-readable description for a QL DK endless tape.

        Falls back to ``"<N>mm DK"`` for unknown widths so the method never
        raises (mirrors PTP750WDriver.describe_tape Finding F6 fix).
        """
        for spec in self.supported_tapes:
            if spec.width_mm == width_mm:
                return TapeDescription(label=f"{width_mm}mm DK")
        return TapeDescription(label=f"{width_mm}mm DK")

    def make_queue_printer(
        self,
        tape_registry: TapeRegistry,
        *,
        default_media_type: MediaType = MediaType.CONTINUOUS_LENGTH_TAPE,
        printer_id: UUID | None = None,
    ) -> _QLQueuePrinter:
        pid = printer_id if printer_id is not None else uuid4()
        return _QLQueuePrinter(
            driver=self,
            backend=self._backend,
            tape_registry=tape_registry,
            default_media_type=default_media_type,
            printer_id=pid,
        )


class QL820NWBDriver(_QLDriverBase):
    """Driver for the Brother QL-820NWB. Bound to one PrinterBackend at construction.

    QL-820NWB specs:
      - 300 DPI (horizontal and vertical)
      - 696 print-head pins (62mm tape — maximum)
      - two_color capable (black + red on DK-2251), but red=False in Phase 1i
    """

    model_id = "QL-820NWB"
    default_model = True  # the reference model: a new QL printer starts with it
    pjl_signatures: ClassVar[list[str]] = ["QL-820NWB"]
    snmp_model_oid_value_substr = "QL-820NWB"
    dpi = (300, 300)
    print_head_pins = 696  # printable dots of the 62 mm roll (the head has 720 pins)
    supported_tapes: ClassVar[tuple[TapeSpec, ...]] = QL_DK_ENDLESS_TAPES
    two_color: ClassVar[bool] = True  # black and red on DK-2251; printed black only (red=False)
    untested: ClassVar[bool] = False


class QL1110NWBDriver(_QLDriverBase):
    """Driver for the Brother QL-1110NWB on continuous DK rolls from 12 to 102 mm (#259).

    300 dpi, 1164 printable pins on 102 mm (``brother_ql`` label ``"102"``), black only
    (``brother_ql`` model ``two_color=False``), full cut. Not printed on hardware yet: a community
    tester's report on #259 is part of the 1.8.0 release checklist.
    """

    model_id = "QL-1110NWB"
    pjl_signatures: ClassVar[list[str]] = ["QL-1110NWB"]
    snmp_model_oid_value_substr = "QL-1110NWB"
    dpi = (300, 300)
    print_head_pins = 1164  # printable dots of the 102 mm roll (head: 162 bytes, 1296 pins)
    supported_tapes: ClassVar[tuple[TapeSpec, ...]] = QL_DK_1110_ENDLESS_TAPES
    two_color: ClassVar[bool] = False
    untested: ClassVar[bool] = True


class _QLQueuePrinter:
    """Private _PrinterLike adapter — produced by a QL driver's make_queue_printer."""

    def __init__(
        self,
        *,
        driver: _QLDriverBase,
        backend: PrinterBackend,
        tape_registry: TapeRegistry,
        default_media_type: MediaType,
        printer_id: UUID,
    ) -> None:
        self._driver = driver
        self._backend = backend
        self._tape_registry = tape_registry
        self._default_media_type = default_media_type
        self.id: UUID = printer_id

    async def print_image(self, image: Image.Image, *, tape_mm: int, **options: Any) -> None:
        """Print one image. ``half_cut`` is never forwarded: QL has none (full cut only).

        ``orientation`` (#258) comes from the job options as ``"across"``/``"along"`` (or is
        missing for jobs queued before #258) and decides the backend's rotation.
        """
        media_type = options.pop("media_type", self._default_media_type)
        tape_spec = self._tape_registry.lookup_ql(self._driver.model_id, tape_mm, media_type)
        # The PrinterBackend protocol has no ``orientation``; the QL backend does.
        backend: Any = self._backend
        # #393: the test print decides how this printer confirms its prints.
        detect = bool(options.pop("detect_confirmation", False))
        await backend.print_image(
            image,
            tape_spec,
            auto_cut=bool(options.pop("auto_cut", True)),
            high_resolution=bool(options.pop("high_resolution", False)),
            orientation=_orientation(options.pop("orientation", None)),
            **({"detect_confirmation": True} if detect else {}),
        )

    async def print_images(
        self,
        images: list[Image.Image],
        *,
        tape_mm: int,
        **options: Any,
    ) -> None:
        """Phase 1k.2: Adapter-Methode für Queue-BatchJob → backend.print_images.

        QL-Series unterstützt kein half_cut — Adapter erzwingt intern False,
        unabhängig vom Caller-Wert.

        Gemini-Review G-R2-1 (PR #106): lookup_ql benötigt tape_mm UND
        media_type — analog zu _PTPQueuePrinter.print_images. Nur mit tape_mm
        würfe lookup_ql einen TypeError. #259: und das Modell, dessen Rollen gelten.
        """
        from app.printer_backends.exceptions import PrintFailedError, refused_before_sending
        from app.services.tape_registry import UnknownTapeError

        media_type = options.pop("media_type", self._default_media_type)
        try:
            tape_spec = self._tape_registry.lookup_ql(self._driver.model_id, tape_mm, media_type)
        except UnknownTapeError as exc:
            # #277: no tape spec: refused before anything was sent, the labels did not print.
            raise refused_before_sending(PrintFailedError(str(exc))) from exc
        backend: Any = self._backend  # protocol lacks ``orientation`` (#258), see print_image
        await backend.print_images(
            images,
            tape_spec,
            auto_cut=bool(options.pop("auto_cut", True)),
            high_resolution=bool(options.pop("high_resolution", False)),
            half_cut=False,  # QL-Series erzwingt half_cut=False
            orientation=_orientation(options.pop("orientation", None)),
        )

    def check_label_lengths(
        self, images: list[Image.Image], *, tape_mm: int, **options: Any
    ) -> None:
        """Audit run 27: refuse labels longer than the tape allows when they are submitted
        (``TapeLabelTooLongError``), measured by this printer's backend as it would send them.
        A tape without a spec is left to the send, which refuses it there."""
        from app.services.tape_registry import UnknownTapeError

        media_type = options.get("media_type", self._default_media_type)
        try:
            tape_spec = self._tape_registry.lookup_ql(self._driver.model_id, tape_mm, media_type)
        except UnknownTapeError:
            return
        check = getattr(self._backend, "check_label_lengths", None)
        if check is None:
            return
        check(
            images,
            tape_spec,
            high_resolution=bool(options.get("high_resolution", False)),
            orientation=_orientation(options.get("orientation")),
        )

    post_send_settle_s: float | None = None
    """Wait before the status is read after sending (#389). ``None``: the backend's own
    ``post_send_settle_s`` (the mock backend has no printer to wait for), else
    ``POST_SEND_SETTLE_S``."""

    def roll_at_send(self) -> dict[str, object] | None:
        """#389: the roll the backend's last send was checked against, for the job record."""
        get = getattr(type(self._backend), "roll_at_send", None)
        return None if get is None else get(self._backend)

    async def check_status(self) -> None:
        """#277: the status check after each group of a tape run (``check_after_send``)."""
        await self.check_after_send()

    async def check_after_send(self) -> None:
        """#389: after a job was sent, read the status once; an error state fails the job.

        Raises ``TapeEmptyError``, ``PrinterCoverOpenError``, ``PrinterReportedError`` (any
        other error bit) or ``PrinterOfflineError`` when the status cannot be read.
        Not verified on hardware whether the QL-820NWB sets ``noPaper`` when a DK roll ends, or
        which bit it sets for a wrong roll type; the brother_ql network backend reads nothing
        back while printing.
        """
        settle_s = self.post_send_settle_s
        if settle_s is None:
            settle_s = float(getattr(self._backend, "post_send_settle_s", POST_SEND_SETTLE_S))
        await check_after_send(self._backend, settle_s=settle_s)


def _orientation(value: object) -> LabelOrientation | None:
    """Job option -> ``LabelOrientation``; ``None`` (pre-#258 job) keeps the heuristic."""
    if value is None:
        return None
    return LabelOrientation(str(value))


# Module-level registration so any import path triggers it.
# cast: the QL drivers satisfy PrinterModel structurally at runtime.
ModelRegistry.register(cast("type[PrinterModel]", QL820NWBDriver))
ModelRegistry.register(cast("type[PrinterModel]", QL1110NWBDriver))
