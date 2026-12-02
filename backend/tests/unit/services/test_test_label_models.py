# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The test label's band comes from the model's own tapes (#259): 102 mm only on the QL-1110NWB."""

from __future__ import annotations

import pytest
from app.printer_backends.exceptions import UnsupportedTapeError
from app.printer_models.registry import ModelRegistry
from app.services.test_label import TapeBand, test_label_band


@pytest.fixture(autouse=True)
def _discovered() -> None:
    ModelRegistry.ensure_discovered()


def test_test_label_offers_102_only_on_ql1110nwb() -> None:
    assert test_label_band("brother_ql", "QL-1110NWB", 102) == TapeBand(1164, 300)
    with pytest.raises(UnsupportedTapeError):
        test_label_band("brother_ql", "QL-820NWB", 102)


def test_test_label_of_the_ql820nwb_is_unchanged() -> None:
    for width, dots in ((12, 106), (29, 306), (38, 413), (50, 554), (54, 590), (62, 696)):
        assert test_label_band("brother_ql", "QL-820NWB", width) == TapeBand(dots, 300)


def test_a_ql_model_without_a_driver_keeps_the_endless_dk_table() -> None:
    """As with P-touch, a model the hub does not know never breaks the test print."""
    assert test_label_band("brother_ql", "QL-9999", 62) == TapeBand(696, 300)
    with pytest.raises(UnsupportedTapeError):
        test_label_band("brother_ql", "QL-9999", 102)


def test_mock_backend_with_the_ql1110nwb_gets_its_band() -> None:
    assert test_label_band("mock", "QL-1110NWB", 102) == TapeBand(1164, 300)


def test_the_102_mm_test_label_renders_on_the_whole_band() -> None:
    from app.services.test_label import TapeTestText, render_test_label

    text = TapeTestText(
        printer="Office QL-1110NWB",
        width_mm=102,
        printed_at="2026-12-01 10:00",
        version="1.8.0",
        qr_payload="https://example.invalid/printers/1",
    )
    image = render_test_label(102, text, TapeBand(1164, 300))
    assert 1164 in image.size
