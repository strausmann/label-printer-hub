# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""``spool_swatch`` is the Swatch label again, in every consumer (#503).

1.8.0 first mapped the value to Classic (#493, ADR 0051). That mapping is gone: a stored job or
sheet cell with ``spool_swatch`` prints the label of 1.7.x, and Classic, Tower and Swatch are
three different drawings. Each test below fails when a consumer sends the value to Classic.
"""

from __future__ import annotations

from typing import Any

import pytest
from app.schemas import content_type as content_type_module
from app.schemas.content_type import ContentType, is_spool_label, spool_kind
from app.schemas.label_data import LabelData
from app.schemas.label_layout import LabelOrientation
from app.services.layout_engine import LayoutEngine
from app.services.spool_swatch import render_tape_swatch, swatch_for_batch
from app.sheets.cell_label import summary_of
from app.sheets.cell_render import DEFAULT_CELL_RENDERER, map_content_type

from tests.helpers.spool_label import SAMPLE_URL, spool

SWATCH = ContentType.SPOOL_SWATCH
CLASSIC = ContentType.SPOOL_CLASSIC
TOWER = ContentType.SPOOL_TOWER


def _data() -> LabelData:
    return LabelData(source_app="spoolman", qr_payload=SAMPLE_URL, swatch=spool(title="PETG"))


def _engine(ct: ContentType, tape_mm: int = 62) -> bytes:
    return LayoutEngine().render(tape_mm, ct, _data()).tobytes()


def _sheet(ct: ContentType) -> bytes:
    cell = DEFAULT_CELL_RENDERER.render(
        box_w_mm=61.5, box_h_mm=36.1, dpi=300, content_type=ct, data=_data()
    )
    return cell.image.tobytes()


def _queue(ct: ContentType, tape_mm: int = 62, orientation: str = "across") -> bytes:
    from app.services.print_queue import PrintQueue

    queue = PrintQueue([], store=None, engine=LayoutEngine())  # type: ignore[arg-type]
    payload = {
        "label_data": _data().model_dump(),
        "content_type": ct.value,
        "rendered_tape_mm": tape_mm,
        "options": {"orientation": orientation},
    }
    return queue._rerender_from_db_payload(payload).tobytes()


def test_the_value_is_not_mapped_to_classic_any_more() -> None:
    assert not hasattr(content_type_module, "canonical")
    assert spool_kind(SWATCH) == "swatch"
    assert spool_kind(CLASSIC) == "classic"
    assert spool_kind(TOWER) == "tower"
    assert is_spool_label(SWATCH)


@pytest.mark.parametrize("consumer", [_engine, _sheet, _queue], ids=lambda f: f.__name__)
def test_swatch_is_drawn_unlike_classic_and_tower_in_every_consumer(consumer: Any) -> None:
    swatch = consumer(SWATCH)
    assert swatch != consumer(CLASSIC)
    assert swatch != consumer(TOWER)


def test_engine_draws_the_swatch_of_1_7_x_on_62_mm() -> None:
    expected = render_tape_swatch(_data().swatch, SAMPLE_URL, 62)  # type: ignore[arg-type]
    assert _engine(SWATCH) == expected.tobytes()


def test_a_stored_swatch_job_rerenders_as_the_swatch_label() -> None:
    expected = render_tape_swatch(_data().swatch, SAMPLE_URL, 62)  # type: ignore[arg-type]
    assert _queue(SWATCH) == expected.tobytes()


def test_a_stored_swatch_job_turns_to_the_batch_direction_of_its_tape() -> None:
    """50 mm is an ``along`` swatch: in an ``across`` batch it is turned as the backend would."""
    own = render_tape_swatch(_data().swatch, SAMPLE_URL, 50)  # type: ignore[arg-type]
    assert _queue(SWATCH, 50, "along") == own.tobytes()
    turned = swatch_for_batch(own, 50, LabelOrientation.ACROSS)
    assert _queue(SWATCH, 50, "across") == turned.tobytes()


def test_the_summary_and_the_text_fallback_treat_all_three_alike() -> None:
    def summary(ct: ContentType) -> Any:
        label = {"content_type": ct.value, "label_data": _data().model_dump(mode="json")}
        first, _ = summary_of(label) or ("", "")
        return first

    assert summary(SWATCH) == summary(CLASSIC) == summary(TOWER)
    assert map_content_type(SWATCH, allow_qr=False) == map_content_type(CLASSIC, allow_qr=False)
