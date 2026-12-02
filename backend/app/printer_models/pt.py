# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Brother PT-Series (P-touch) drivers and their tape data.

Tape data source: Brother Raster Command Reference (PT-E550W / PT-P710BT / PT-P750W) v1.02.
The numbers here come straight from the manufacturer's printable-area tables.

Every P-touch model the hub drives has a driver here, with its metadata (#413): the PT-P750W is
tested on hardware; the PT-E550W and the PT-P900 family are driven the same way through their
``ptouch`` library class and are marked ``untested``.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, ClassVar, Literal, cast
from uuid import UUID, uuid4

import ptouch
from PIL import Image

from app.models.tape import TapeSpec
from app.printer_backends.base import PrinterBackend
from app.printer_backends.post_send import POST_SEND_SETTLE_S, check_after_send
from app.printer_models.base import PrinterModel
from app.printer_models.registry import ModelRegistry
from app.services.producers.tape_description import TapeDescription
from app.services.status_block import MediaType, StatusBlock

if TYPE_CHECKING:
    from app.services.tape_registry import TapeRegistry

# TZe laminated tapes. The non-laminated TZe-N* variants share the same
# print-area geometry — only the material differs — so we reuse this list
# for MediaType.NON_LAMINATED in the registry.
PT_TZE_TAPES: tuple[TapeSpec, ...] = (
    TapeSpec(
        width_mm=4,
        media_type=MediaType.LAMINATED,
        print_area_pins=24,
        print_area_dots=24,
        bytes_per_raster=16,
        min_length_mm=4.4,
        max_length_mm=1000,
        cutter_min_length_mm=24.5,
    ),
    TapeSpec(
        width_mm=6,
        media_type=MediaType.LAMINATED,
        print_area_pins=32,
        print_area_dots=32,
        bytes_per_raster=16,
        min_length_mm=4.4,
        max_length_mm=1000,
        cutter_min_length_mm=24.5,
    ),
    TapeSpec(
        width_mm=9,
        media_type=MediaType.LAMINATED,
        print_area_pins=50,
        print_area_dots=50,
        bytes_per_raster=16,
        min_length_mm=4.4,
        max_length_mm=1000,
        cutter_min_length_mm=24.5,
    ),
    TapeSpec(
        width_mm=12,
        media_type=MediaType.LAMINATED,
        print_area_pins=70,
        print_area_dots=70,
        bytes_per_raster=16,
        min_length_mm=4.4,
        max_length_mm=1000,
        cutter_min_length_mm=24.5,
    ),
    TapeSpec(
        width_mm=18,
        media_type=MediaType.LAMINATED,
        print_area_pins=112,
        print_area_dots=112,
        bytes_per_raster=16,
        min_length_mm=4.4,
        max_length_mm=1000,
        cutter_min_length_mm=24.5,
    ),
    TapeSpec(
        width_mm=24,
        media_type=MediaType.LAMINATED,
        print_area_pins=128,
        print_area_dots=128,
        bytes_per_raster=16,
        min_length_mm=4.4,
        max_length_mm=1000,
        cutter_min_length_mm=24.5,
    ),
)

# Heat-shrink tubing 2:1 (status-block media-type byte = 0x11).
# Widths are nominal — actual tape is slightly narrower (e.g. 12mm HS = ~11.7mm).
# Pin counts are the Brother-published values.
PT_HS_2_1_TAPES: tuple[TapeSpec, ...] = (
    TapeSpec(
        width_mm=6,
        media_type=MediaType.HEAT_SHRINK_2_1,
        print_area_pins=28,
        print_area_dots=28,
        bytes_per_raster=16,
        min_length_mm=4.4,
        max_length_mm=500,
        cutter_min_length_mm=24.5,
    ),
    TapeSpec(
        width_mm=9,
        media_type=MediaType.HEAT_SHRINK_2_1,
        print_area_pins=48,
        print_area_dots=48,
        bytes_per_raster=16,
        min_length_mm=4.4,
        max_length_mm=500,
        cutter_min_length_mm=24.5,
    ),
    TapeSpec(
        width_mm=12,
        media_type=MediaType.HEAT_SHRINK_2_1,
        print_area_pins=66,
        print_area_dots=66,
        bytes_per_raster=16,
        min_length_mm=4.4,
        max_length_mm=500,
        cutter_min_length_mm=24.5,
    ),
    TapeSpec(
        width_mm=18,
        media_type=MediaType.HEAT_SHRINK_2_1,
        print_area_pins=106,
        print_area_dots=106,
        bytes_per_raster=16,
        min_length_mm=4.4,
        max_length_mm=500,
        cutter_min_length_mm=24.5,
    ),
    TapeSpec(
        width_mm=24,
        media_type=MediaType.HEAT_SHRINK_2_1,
        print_area_pins=128,
        print_area_dots=128,
        bytes_per_raster=16,
        min_length_mm=4.4,
        max_length_mm=500,
        cutter_min_length_mm=24.5,
    ),
)


# === First-Print: PT-P750W driver + queue-printer bridge ===

_pt_log = logging.getLogger(__name__)


class _PTouchDriver:
    """What every P-touch driver shares: bound to one PrinterBackend at construction.

    Implements PrinterModel and provides make_queue_printer() for the queue. A subclass names
    the model (``model_id``, signatures, ``dpi``, ``print_head_pins``, ``ptouch_class``,
    ``untested``); it has no ``model_id`` itself, so the registry never registers it.
    """

    backend: ClassVar[Literal["ptouch", "brother_ql"]] = "ptouch"
    family: ClassVar[Literal["pt", "ql"]] = "pt"
    # The tapes the hub prints on a P-touch model: the tables TapeRegistry.lookup_pt uses (no
    # 36 mm, which the PT-P900 family takes but the hub has no geometry for). A hub limit, not
    # the device's range; a model whose ptouch class has no heat-shrink tubes narrows it.
    supported_tapes: ClassVar[tuple[TapeSpec, ...]] = PT_TZE_TAPES + PT_HS_2_1_TAPES
    has_cutter: ClassVar[bool] = True
    # False: a full cutter only. A half cut sent to such a model switches the auto cut off, so the
    # tape backend cuts fully instead (``PTouchBackend.half_cut_supported``).
    half_cut_supported: ClassVar[bool] = True
    default_model: ClassVar[bool] = False
    two_color: ClassVar[bool] = False
    untested: ClassVar[bool] = True
    ptouch_class: ClassVar[type]

    def __init__(self, backend: PrinterBackend) -> None:
        self._backend = backend

    async def query_status(
        self,
        host: str,
        port: int = 9100,  # noqa: ARG002
        timeout_s: float = 5.0,  # noqa: ARG002
    ) -> StatusBlock:
        # Protocol requires `host` positionally. The driver is bound to a
        # backend that already knows its host. Empty string = "use bound
        # backend's host"; a non-matching non-empty host raises loudly.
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
        """Encoding is owned by the backend (ptouch handles raster build).

        First-Print happy path goes through backend.print_image() and does
        NOT call this method. Raise loudly so unintended callers fail fast.
        """
        raise NotImplementedError(
            f"{type(self).__name__} delegates encoding to backend.print_image(). "
            "build_print_job() will be implemented when a real caller "
            "(raw-export, debugging, non-library backend) appears."
        )

    def describe_tape(self, width_mm: int) -> TapeDescription:
        """Return a human-readable description for a PT-Series tape of *width_mm* mm.

        Checks PT_TZE_TAPES (laminated TZe) first, then PT_HS_2_1_TAPES
        (heat-shrink 2:1).  Falls back to ``"<N>mm"`` for unknown widths so
        the method never raises (Finding F6).
        """
        for spec in PT_TZE_TAPES:
            if spec.width_mm == width_mm:
                return TapeDescription(label=f"{width_mm}mm TZe")
        for spec in PT_HS_2_1_TAPES:
            if spec.width_mm == width_mm:
                return TapeDescription(label=f"{width_mm}mm HS")
        # Unknown width — safe fallback
        return TapeDescription(label=f"{width_mm}mm")

    def make_queue_printer(
        self,
        tape_registry: TapeRegistry,
        *,
        default_media_type: MediaType = MediaType.LAMINATED,
        printer_id: UUID | None = None,
    ) -> _PTPQueuePrinter:
        pid = printer_id if printer_id is not None else uuid4()
        return _PTPQueuePrinter(
            driver=self,
            backend=self._backend,
            tape_registry=tape_registry,
            default_media_type=default_media_type,
            printer_id=pid,
        )


class PTP750WDriver(_PTouchDriver):
    """Brother PT-P750W, the P-touch model tested on hardware."""

    model_id = "PT-P750W"
    pjl_signatures: ClassVar[list[str]] = ["PT-P750W"]
    snmp_model_oid_value_substr = "PT-P750W"
    dpi = (180, 180)
    print_head_pins = 128
    untested: ClassVar[bool] = False
    default_model = True  # the reference model: a new P-touch printer starts with it
    ptouch_class: ClassVar[type] = ptouch.PTP750W


# The models the tape backend's class map drove before #413 without a driver: same behaviour as
# the PT-P750W, never printed on (untested). dpi = the class's RESOLUTION_DPI, pins = TOTAL_PINS,
# read from the installed ptouch 1.1 classes (tests/unit/printer_models/test_driver_metadata.py
# compares them).


class PTE550WDriver(_PTouchDriver):
    """Brother PT-E550W (untested)."""

    model_id = "PT-E550W"
    pjl_signatures: ClassVar[list[str]] = ["PT-E550W"]
    snmp_model_oid_value_substr = "PT-E550W"
    dpi = (180, 180)
    print_head_pins = 128
    ptouch_class: ClassVar[type] = ptouch.PTE550W


class PTP900Driver(_PTouchDriver):
    """Brother PT-P900 (untested)."""

    model_id = "PT-P900"
    pjl_signatures: ClassVar[list[str]] = ["PT-P900"]
    snmp_model_oid_value_substr = "PT-P900"
    dpi = (360, 360)
    print_head_pins = 560
    ptouch_class: ClassVar[type] = ptouch.PTP900


class PTP900WDriver(_PTouchDriver):
    """Brother PT-P900W (untested)."""

    model_id = "PT-P900W"
    pjl_signatures: ClassVar[list[str]] = ["PT-P900W"]
    snmp_model_oid_value_substr = "PT-P900W"
    dpi = (360, 360)
    print_head_pins = 560
    ptouch_class: ClassVar[type] = ptouch.PTP900W


class PTP910BTDriver(_PTouchDriver):
    """Brother PT-P910BT (untested). Laminated tapes only: its ``ptouch`` class has no
    heat-shrink tube configuration (``ptouch.printers.PTP910BT.PIN_CONFIGS``)."""

    model_id = "PT-P910BT"
    pjl_signatures: ClassVar[list[str]] = ["PT-P910BT"]
    snmp_model_oid_value_substr = "PT-P910BT"
    dpi = (360, 360)
    print_head_pins = 560
    supported_tapes: ClassVar[tuple[TapeSpec, ...]] = PT_TZE_TAPES
    ptouch_class: ClassVar[type] = ptouch.PTP910BT


class PTP950NWDriver(_PTouchDriver):
    """Brother PT-P950NW (untested)."""

    model_id = "PT-P950NW"
    pjl_signatures: ClassVar[list[str]] = ["PT-P950NW"]
    snmp_model_oid_value_substr = "PT-P950NW"
    dpi = (360, 360)
    print_head_pins = 560
    ptouch_class: ClassVar[type] = ptouch.PTP950NW


class PTD600Driver(PTP750WDriver):
    """Driver for the Brother PT-D600: the PT-P750W driver under its own model id.

    The PT-D600 has the same print head (128 pins, 180 dpi), raster commands and TZe tapes as
    the PT-P750W, but a full cutter only and no network: it reaches the hub through a USB
    network bridge (``examples/usb-bridge/``), which reports it as ``MDL:PT-D600``. The backend
    prints it with the PT-P750W's ``ptouch`` class and never sends it a half cut.
    """

    model_id = "PT-D600"
    # Set on purpose, not inherited: the hub has printed on a real PT-D600 (a contributor's test,
    # the printer then set up as PT-P750W, which sends the same bytes). What no hardware has run
    # yet is this driver itself (model id, PJL recognition, the full cut): covered by tests only.
    untested: ClassVar[bool] = False
    default_model = False  # subclasses the PT-P750W driver: do not inherit its default flag
    half_cut_supported: ClassVar[bool] = False
    pjl_signatures: ClassVar[list[str]] = ["PT-D600"]
    snmp_model_oid_value_substr = "PT-D600"


class _PTPQueuePrinter:
    """Private _PrinterLike adapter — produced by a P-touch driver's make_queue_printer."""

    def __init__(
        self,
        *,
        driver: _PTouchDriver,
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
        media_type = options.pop("media_type", self._default_media_type)
        tape_spec = self._tape_registry.lookup_pt(tape_mm, media_type)
        # Phase 1k.2 Bug-Fix: half_cut + last_page wurden vorher NICHT forwarded.
        # PR #100 Fix (last_page→feed) landete in PTouchBackend, aber der Adapter
        # hat beide Kwargs still aus options.pop() geworfen ohne sie weiterzureichen.
        # #393: the test print decides how this printer confirms its prints.
        detect = bool(options.pop("detect_confirmation", False))
        # M3: the test label is drawn at the model's pins and says so; others at 180 dpi.
        drawn = options.pop("drawn_dpi", None)
        backend: Any = self._backend  # the protocol has no ``detect_confirmation``
        await backend.print_image(
            image,
            tape_spec,
            auto_cut=bool(options.pop("auto_cut", True)),
            high_resolution=bool(options.pop("high_resolution", False)),
            half_cut=bool(options.pop("half_cut", False)),
            last_page=bool(options.pop("last_page", True)),
            **({"detect_confirmation": True} if detect else {}),
            **({"drawn_dpi": int(drawn)} if drawn is not None else {}),
        )

    async def print_images(
        self,
        images: list[Image.Image],
        *,
        tape_mm: int,
        **options: Any,
    ) -> None:
        """Phase 1k.2: Adapter-Methode für Queue-BatchJob → backend.print_images."""
        from app.printer_backends.exceptions import PrintFailedError, refused_before_sending
        from app.services.tape_registry import UnknownTapeError

        media_type = options.pop("media_type", self._default_media_type)
        try:
            tape_spec = self._tape_registry.lookup_pt(tape_mm, media_type)
        except UnknownTapeError as exc:
            # #277: no tape spec: refused before anything was sent, the labels did not print.
            raise refused_before_sending(PrintFailedError(str(exc))) from exc
        await self._backend.print_images(
            images,
            tape_spec,
            auto_cut=bool(options.pop("auto_cut", True)),
            high_resolution=bool(options.pop("high_resolution", False)),
            half_cut=bool(options.pop("half_cut", True)),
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
            tape_spec = self._tape_registry.lookup_pt(tape_mm, media_type)
        except UnknownTapeError:
            return
        check = getattr(self._backend, "check_label_lengths", None)
        if check is None:
            return
        drawn = options.get("drawn_dpi")
        check(
            images,
            tape_spec,
            high_resolution=bool(options.get("high_resolution", False)),
            **({"drawn_dpi": int(drawn)} if drawn is not None else {}),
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
        """
        settle_s = self.post_send_settle_s
        if settle_s is None:
            settle_s = float(getattr(self._backend, "post_send_settle_s", POST_SEND_SETTLE_S))
        await check_after_send(self._backend, settle_s=settle_s)


# Module-level registration so any import path triggers it.
# cast: the drivers satisfy PrinterModel structurally at runtime;
# mypy cannot verify Protocol conformance for class-level attributes.
for _driver in (
    PTP750WDriver,
    PTD600Driver,
    PTE550WDriver,
    PTP900Driver,
    PTP900WDriver,
    PTP910BTDriver,
    PTP950NWDriver,
):
    ModelRegistry.register(cast("type[PrinterModel]", _driver))
del _driver
