# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""PTouchBackend — wraps the `ptouch` Python library for Brother PT-Series.

Status queries go through query_status_over_socket; print calls run the synchronous library in
asyncio.to_thread and rewrap its exceptions as our PrinterError subtypes (#395: status reads in
``ptouch_status``, raw send in ``ptouch_raw``). The names tests patch (``_ptouch_print``,
``_ptouch_print_multi``, ``query_preflight``) are imported here and every call site stays here.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

from PIL import Image

if TYPE_CHECKING:
    import httpx

from app.models.tape import TapeSpec
from app.printer_backends.exceptions import PrinterError, TapeMismatchError, refused_before_sending
from app.printer_backends.ptouch_raw import (  # noqa: F401 — patched by tests, shared with callers
    _PTOUCH_MODELS_WITHOUT_HALF_CUT,
    _PTOUCH_TAPE_CLASSES,
    _ptouch_class,
    _ptouch_errors,
    _ptouch_print,
    _ptouch_print_multi,
    _ptouch_render,
    _require_tape_class,
)
from app.printer_backends.ptouch_status import (
    preflight_check_impl,
    query_status_impl,
    read_status_impl,
)
from app.printer_backends.snmp_helper import PreflightStatus, query_preflight, roll_record
from app.printer_backends.status_query import query_status_over_socket
from app.printer_backends.tape_confirmation import (
    TapeIppTransport,
    TapeSendState,
    check_label_lengths,
    label_length_mm,
)
from app.printer_models.registry import ModelNotFoundError, ModelRegistry
from app.schemas.tape_geometry import GEOMETRY_DPI
from app.services.status_block import StatusBlock

_logger = logging.getLogger(__name__)


def _ptouch_model_ids() -> list[str]:
    """The model ids of the registered P-touch drivers, sorted (for the unknown-model refusal)."""
    ModelRegistry.ensure_discovered()
    ids = {
        str(getattr(d, "model_id", "?"))
        for d in (e if isinstance(e, type) else type(e) for e in ModelRegistry.all())
        if isinstance(getattr(d, "ptouch_class", None), type)
    }
    return sorted(ids)


class PTouchBackend:
    """PrinterBackend backed by the ptouch library."""

    backend_id = "ptouch"
    half_cut_supported: bool = True

    def __init__(
        self,
        host: str,
        *,
        port: int = 9100,
        model_id: str,
        community: str = "public",
        ipp_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not host:
            raise ValueError("PTouchBackend requires a non-empty host")
        try:
            printer_cls = _ptouch_class(model_id)  # the driver of the model has the class (#413)
        except ModelNotFoundError:
            raise ValueError(
                f"Unknown printer_model {model_id!r}; known: {_ptouch_model_ids()}"
            ) from None
        self.host = host
        self._port = port
        self._model_id = model_id
        # A model with a full cutter only (PT-D600) never gets a half cut: the batch route reads
        # this, and print_image/print_images cut fully when a caller asks for a half cut anyway.
        self.half_cut_supported = model_id not in _PTOUCH_MODELS_WITHOUT_HALF_CUT
        # Fixed at construction: a backend keeps the resolution of the model it was built for.
        self._dpi = int(getattr(printer_cls, "RESOLUTION_DPI", GEOMETRY_DPI))
        if self._dpi % GEOMETRY_DPI:
            raise ValueError(
                f"printer_model {model_id!r} prints at {self._dpi} dpi; the hub draws tape labels "
                f"at {GEOMETRY_DPI} dpi and scales them only by a whole factor"
            )
        # The stored SNMP community (#296): the preflight asks with it, like discovery does.
        self._community = community
        # #389: the status read right before the last send (``None``: none was read for it).
        self.last_send_status: PreflightStatus | None = None
        # #393: IPP or TCP 9100, the labels sent and the IPP jobs to confirm after sending.
        self.send_state = TapeSendState(host, TapeIppTransport(host, transport=ipp_transport))

    def at_head_resolution(
        self, image: Image.Image, *, drawn_dpi: int = GEOMETRY_DPI
    ) -> Image.Image:
        """*image*, drawn at *drawn_dpi*, in dots of this model's head (#413, review I1).

        The layout engine draws a tape label for the 180 dpi geometry (``TAPE_GEOMETRY``, the
        default) and ``ptouch`` pastes it unscaled into the model's pins: on a 360 dpi model
        (PT-P900 family) it would print at half size, so it is scaled by ``dpi // drawn_dpi`` in
        both directions, nearest neighbour, so QR modules and text stay sharp and the length on
        the tape stays the same. The test label is drawn at the model's own pins
        (``test_label_band``) and its caller says so with ``drawn_dpi=dpi``: it passes unchanged.
        The caller decides, never the image's height (whole-branch review 1.8.0, M3); each print
        path scales exactly once.
        """
        if drawn_dpi <= 0 or self._dpi % drawn_dpi:
            raise ValueError(
                f"an image drawn at {drawn_dpi} dpi cannot be scaled to {self._dpi} dpi by a "
                "whole factor"
            )
        factor = self._dpi // drawn_dpi
        if factor == 1:
            return image
        return image.resize((image.width * factor, image.height * factor), Image.Resampling.NEAREST)

    def check_label_lengths(
        self,
        images: list[Image.Image],
        tape_spec: TapeSpec,
        *,
        drawn_dpi: int = GEOMETRY_DPI,
        **_options: Any,
    ) -> list[float]:
        """The tape length of each label, drawn at *drawn_dpi*; ``TapeLabelTooLongError``
        (``nothing_sent``) for a label longer than the tape allows (R26-2). Called at submit
        and again by the send, both times with the image as drawn: the length of an image is
        its long side at the resolution it was drawn at, so nothing is scaled here."""
        lengths = [label_length_mm(image, drawn_dpi) for image in images]
        check_label_lengths(lengths, tape_spec.max_length_mm)
        return lengths

    @property
    def dpi(self) -> int:
        """The model's raster resolution along the tape (``RESOLUTION_DPI`` of the driver's
        ``ptouch`` class: 180 or 360); high resolution doubles the dots, not the length (R26-2)."""
        return self._dpi

    @classmethod
    def from_settings(cls, settings: Any) -> PTouchBackend:
        host = getattr(settings, "pt750w_host", "") or ""
        if not host:
            raise ValueError(
                "Empty pt750w_host with printer_backend=ptouch — "
                "set LABELYARD_PT750W_HOST to the printer's IP/hostname."
            )
        model_id = getattr(settings, "printer_model", None)
        if not model_id:
            raise ValueError(
                "Empty printer_model with printer_backend=ptouch — set the printer's model "
                "(one of the registered P-touch drivers)."
            )
        return cls(
            host=host,
            port=int(getattr(settings, "pt750w_port", 9100)),
            model_id=str(model_id),
        )

    async def query_status(self) -> StatusBlock:
        return await query_status_impl(self.host, self._port, query=query_status_over_socket)

    async def read_status(
        self,
        *,
        community: str | None = None,
        timeout_s: float = 3.0,
    ) -> PreflightStatus:
        """One SNMP read (``ptouch_status.read_status_impl``); never refuses on a bit."""
        return await read_status_impl(
            self.host,
            self._community if community is None else community,
            timeout_s,
            self.send_state,
            query_preflight=query_preflight,
        )

    async def preflight_check(
        self,
        *,
        community: str | None = None,
        timeout_s: float = 3.0,
    ) -> PreflightStatus:
        """SNMP preflight: ``read_status`` plus a refusal on every blocking error bit.

        Use this BEFORE submitting a print job. Raises ``PrinterOfflineError`` (SNMP failed),
        ``TapeEmptyError``, ``PrinterCoverOpenError`` or ``PrinterReportedError`` (any other bit
        of ``post_send.HARD_ERROR_FLAGS``, #389). It does NOT raise ``TapeMismatchError``: the
        caller compares ``loaded_tape_mm`` with the request, so this stays agnostic of what is
        printed.
        """
        return await preflight_check_impl(
            lambda: self.read_status(community=community, timeout_s=timeout_s)
        )

    async def _check_before_send(self, tape_spec: TapeSpec) -> None:
        """#389: the status read right before sending, kept for the check after sending and the
        job record; refuses on a blocking bit or a different tape width."""
        status = await self.preflight_check()
        self.last_send_status = status
        if status.loaded_tape_mm != tape_spec.width_mm:
            raise TapeMismatchError(
                expected_mm=tape_spec.width_mm,
                loaded_mm=status.loaded_tape_mm,
            )

    @property
    def flags_before_send(self) -> frozenset[str]:
        """The error bits of the read before the last send (``post_send.check_after_send``)."""
        status = self.last_send_status
        return frozenset(status.error_flags) if status is not None else frozenset()

    def _half_cut_or_full(self, half_cut: bool) -> bool:
        """*half_cut*, or ``False`` on a model with a full cutter only (logged once per print)."""
        if half_cut and not self.half_cut_supported:
            _logger.warning(
                "%s has no half cutter: cutting fully instead of the half cut asked for",
                self._model_id,
            )
            return False
        return half_cut

    def roll_at_send(self) -> dict[str, object] | None:
        """The tape the last send was checked against (#389), for the job record."""
        return roll_record(self.last_send_status)

    async def print_image(
        self,
        image: Image.Image,
        tape_spec: TapeSpec,
        *,
        auto_cut: bool = True,
        high_resolution: bool = False,
        half_cut: bool = False,
        last_page: bool = True,
        detect_confirmation: bool = False,
        drawn_dpi: int = GEOMETRY_DPI,
    ) -> None:
        """SNMP preflight, then one label (#393: IPP Print-Job when the printer takes it, else TCP
        9100; ``detect_confirmation`` (the test print) tries IPP and the check after sending
        stores what works). ``TapeMismatchError`` is raised here after comparing the loaded
        tape with *tape_spec*. ``last_page=False`` is ptouch-py ``feed=False`` (~5mm feed, not
        the ~22.5mm pre-roll between batch items).
        """
        half_cut = self._half_cut_or_full(half_cut)
        self.last_send_status = None
        # R26-2, before any SNMP; measured on the image as drawn, then scaled once (#413, M3).
        (length,) = self.check_label_lengths([image], tape_spec, drawn_dpi=drawn_dpi)
        image = self.at_head_resolution(image, drawn_dpi=drawn_dpi)
        if detect_confirmation:
            self.send_state.reset_counter_gate()  # R3-2: the read below asks for the counter
        try:
            await self._check_before_send(tape_spec)
        except PrinterError as exc:
            refused_before_sending(exc)  # #277: the preflight refused, nothing was sent
            raise

        self.send_state.begin(detect=detect_confirmation)

        async def raw() -> None:
            with _ptouch_errors():
                await asyncio.to_thread(
                    _ptouch_print,
                    self.host,
                    self._port,
                    image,
                    tape_spec.width_mm,
                    model_id=self._model_id,
                    auto_cut=auto_cut,
                    high_resolution=high_resolution,
                    half_cut=half_cut,
                    last_page=last_page,
                )

        data = b""
        if await self.send_state.use_ipp():
            data = await self._render(
                [image],
                tape_spec.width_mm,
                auto_cut=auto_cut,
                high_resolution=high_resolution,
                half_cut=half_cut,
                last_page=last_page,
                multi=False,
            )
        await self.send_state.send(data, 1, raw, length_mm=length)

    async def _render(
        self,
        images: list[Image.Image],
        tape_mm: int,
        *,
        auto_cut: bool,
        high_resolution: bool,
        half_cut: bool,
        last_page: bool = True,
        multi: bool,
    ) -> bytes:
        """#393: the raster bytes of the IPP path, built by ``ptouch`` without sending."""
        try:
            return await asyncio.to_thread(
                _ptouch_render,
                images,
                tape_mm,
                model_id=self._model_id,
                auto_cut=auto_cut,
                high_resolution=high_resolution,
                half_cut=half_cut,
                last_page=last_page,
                multi=multi,
            )
        except PrinterError as exc:
            refused_before_sending(exc)  # nothing was sent
            raise

    async def print_images(
        self,
        images: list[Image.Image],
        tape_spec: TapeSpec,
        *,
        auto_cut: bool = True,
        high_resolution: bool = False,
        half_cut: bool = True,
        drawn_dpi: int = GEOMETRY_DPI,
    ) -> None:
        """Batch-print via ptouch ``print_multi`` — atomic: one SNMP preflight at the start, a
        tape mismatch raises before anything is sent, a 5mm half cut between labels (a full cut
        on a model without a half cutter). *drawn_dpi*: see :meth:`at_head_resolution`."""
        if not images:
            raise ValueError("print_images requires at least one image")
        half_cut = self._half_cut_or_full(half_cut)
        self.last_send_status = None
        # R26-2: the whole batch or none, measured as drawn; then scaled once (#413, M3).
        lengths = self.check_label_lengths(images, tape_spec, drawn_dpi=drawn_dpi)
        images = [self.at_head_resolution(i, drawn_dpi=drawn_dpi) for i in images]
        try:
            _require_tape_class(tape_spec.width_mm)
            await self._check_before_send(tape_spec)
        except PrinterError as exc:
            refused_before_sending(exc)  # #277: no tape class or the preflight said no
            raise

        self.send_state.begin()

        async def raw() -> None:
            with _ptouch_errors():
                await asyncio.to_thread(
                    _ptouch_print_multi,
                    self.host,
                    self._port,
                    images,
                    tape_spec.width_mm,
                    model_id=self._model_id,
                    auto_cut=auto_cut,
                    high_resolution=high_resolution,
                    half_cut=half_cut,
                )

        data = b""
        if await self.send_state.use_ipp():
            data = await self._render(
                images,
                tape_spec.width_mm,
                auto_cut=auto_cut,
                high_resolution=high_resolution,
                half_cut=half_cut,
                multi=True,
            )
        await self.send_state.send(data, len(images), raw, length_mm=sum(lengths))
