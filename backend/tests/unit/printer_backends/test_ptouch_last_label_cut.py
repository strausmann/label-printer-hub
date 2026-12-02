# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A half-cut batch on a PT printer ends with a full cut after the last label.

``ptouch`` 1.1.0 ``print_multi(half_cut=True)`` prints every label, the last one included, with
the auto-cut bit off and the half-cut bit on, so the strip is never cut loose. The tests read the
bytes ``_ptouch_print_multi`` sends and check the two mode commands of every page:

* ``ESC i M`` (``1b 69 4d <mode>``): bit 6 = auto cut.
* ``ESC i K`` (``1b 69 4b <mode>``): bit 2 = half cut.

A page ends with ``0c`` (print) or, on the last page, ``1a`` (print and feed).
"""

from __future__ import annotations

import re

import pytest
from app.printer_backends.ptouch_backend import _ptouch_render
from app.printer_backends.ptouch_raw import _CaptureConnection
from app.printer_models.registry import ModelRegistry
from PIL import Image

_AUTO_CUT = 1 << 6
_HALF_CUT = 1 << 2
_PAGE_START = b"\x1b\x69\x61\x01"
_MODEL = "PT-P750W"


def _images(count: int) -> list[Image.Image]:
    return [Image.new("1", (200, 76), color=1) for _ in range(count)]


def _render(
    count: int, *, half_cut: bool, auto_cut: bool = True, high_resolution: bool = False
) -> bytes:
    return _ptouch_render(
        _images(count),
        12,
        model_id=_MODEL,
        auto_cut=auto_cut,
        high_resolution=high_resolution,
        half_cut=half_cut,
        multi=True,
    )


def _modes(data: bytes, command: bytes) -> list[int]:
    return [m.group(1)[0] for m in re.finditer(re.escape(command) + b"(.)", data, re.DOTALL)]


def _pages(data: bytes) -> list[bytes]:
    """The stream cut at each page start; the first part is the initialisation."""
    return data.split(_PAGE_START)[1:]


def _auto_cut(data: bytes) -> list[bool]:
    return [bool(m & _AUTO_CUT) for m in _modes(data, b"\x1b\x69\x4d")]


def _half_cut(data: bytes) -> list[bool]:
    return [bool(m & _HALF_CUT) for m in _modes(data, b"\x1b\x69\x4b")]


def test_the_last_label_of_a_half_cut_batch_gets_a_full_cut() -> None:
    data = _render(3, half_cut=True)

    assert len(_pages(data)) == 3
    # Labels 1 and 2: half cut between, no full cut. Label 3: full cut, no half cut.
    assert _half_cut(data) == [True, True, False]
    assert _auto_cut(data) == [False, False, True]


def test_the_last_label_still_ends_the_job_with_print_and_feed() -> None:
    data = _render(3, half_cut=True)
    pages = _pages(data)

    # Pages 1 and 2 end with "print" (0c): no feed, so no pre-roll between labels.
    assert pages[0].endswith(b"\x0c")
    assert pages[1].endswith(b"\x0c")
    assert pages[2].endswith(b"\x1a")


def test_a_single_label_with_half_cut_on_gets_a_full_cut() -> None:
    data = _render(1, half_cut=True)

    assert _half_cut(data) == [False]
    assert _auto_cut(data) == [True]
    assert data.endswith(b"\x1a")


def test_one_job_one_initialisation() -> None:
    data = _render(3, half_cut=True)

    assert data.count(b"\x1b@") == 1


def test_without_half_cut_the_bytes_are_the_librarys_own() -> None:
    """half_cut=False is unchanged: every label is cut, the stream is ``print_multi``'s."""
    import ptouch

    ModelRegistry.ensure_discovered()
    printer_cls = ModelRegistry.find_by_model_id(_MODEL).ptouch_class  # type: ignore[union-attr]
    capture = _CaptureConnection()
    printer = printer_cls(connection=capture, high_resolution=False)
    labels = [ptouch.Label(image=img, tape=ptouch.Tape12mm) for img in _images(3)]
    printer.print_multi(labels, high_resolution=False, half_cut=False)

    data = _render(3, half_cut=False)

    assert data == bytes(capture.buf)
    assert _auto_cut(data) == [True, True, True]
    assert _half_cut(data) == [False, False, False]


def test_with_auto_cut_off_the_last_label_stays_uncut() -> None:
    """The caller's ``auto_cut=False`` is kept: half cut between, nothing cut after the last."""
    data = _render(3, half_cut=True, auto_cut=False)

    assert _auto_cut(data) == [False, False, False]
    assert _half_cut(data) == [True, True, False]
    assert _pages(data)[2].endswith(b"\x1a")


def test_with_auto_cut_off_a_single_label_stays_uncut() -> None:
    data = _render(1, half_cut=True, auto_cut=False)

    assert _auto_cut(data) == [False]
    assert _half_cut(data) == [False]
