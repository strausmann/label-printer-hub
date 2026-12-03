# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The deprecated ``spool_swatch`` value means Classic in every consumer (#493, ADR 0051)."""

from __future__ import annotations

from typing import Any

import pytest
from app.schemas.content_type import ContentType, canonical, is_spool_label, spool_kind
from app.schemas.label_data import LabelData
from app.services.layout_engine import LayoutEngine
from app.sheets.cell_label import summary_of
from app.sheets.cell_render import DEFAULT_CELL_RENDERER, map_content_type

from tests.helpers.spool_label import SAMPLE_URL, spool

OLD = ContentType.SPOOL_SWATCH
CLASSIC = ContentType.SPOOL_CLASSIC


def _data() -> LabelData:
    return LabelData(source_app="spoolman", qr_payload=SAMPLE_URL, swatch=spool(title="PETG"))


def _engine(ct: ContentType) -> bytes:
    return LayoutEngine().render(62, ct, _data()).tobytes()


def _sheet(ct: ContentType) -> bytes:
    cell = DEFAULT_CELL_RENDERER.render(
        box_w_mm=61.5, box_h_mm=36.1, dpi=300, content_type=ct, data=_data()
    )
    return cell.image.tobytes()


def _map(ct: ContentType) -> Any:
    return map_content_type(ct, allow_qr=False)


def _summary(ct: ContentType) -> Any:
    label = {"content_type": ct.value, "label_data": _data().model_dump(mode="json")}
    first, _ = summary_of(label) or ("", "")
    return first


def _queue(ct: ContentType) -> bytes:
    from app.services.print_queue import PrintQueue

    queue = PrintQueue([], store=None, engine=LayoutEngine())  # type: ignore[arg-type]
    payload = {
        "label_data": _data().model_dump(),
        "content_type": ct.value,
        "rendered_tape_mm": 62,
        "options": {"orientation": "across"},
    }
    return queue._rerender_from_db_payload(payload).tobytes()


@pytest.mark.parametrize(
    "consumer", [_engine, _sheet, _map, _summary, _queue], ids=lambda f: f.__name__
)
def test_spool_swatch_value_in_every_consumer(consumer: Any) -> None:
    assert consumer(OLD) == consumer(CLASSIC)


def test_kind_helpers_agree_on_the_old_value() -> None:
    assert canonical(OLD) is CLASSIC
    assert spool_kind(OLD) == spool_kind(CLASSIC) == "classic"
    assert is_spool_label(OLD)
