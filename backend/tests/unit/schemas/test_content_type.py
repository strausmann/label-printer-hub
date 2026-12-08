# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Unit tests for ContentType enum."""

from __future__ import annotations

from app.schemas import content_type as content_type_module
from app.schemas.content_type import ContentType, has_qr, is_spool_label, spool_kind


class TestContentType:
    def test_all_values_defined(self) -> None:
        assert {c.value for c in ContentType} == {
            "qr_only",
            "qr_one_line",
            "qr_two_lines",
            "qr_three_lines",
            "text_one_line",
            "text_two_lines",
            "qr_with_listing",
            "spool_swatch",
            "spool_classic",
            "spool_tower",
            "spool_line",
            "spool_two_lines",
            "spool_basic",
        }

    def test_string_value_round_trip(self) -> None:
        assert ContentType("qr_two_lines") == ContentType.QR_TWO_LINES
        assert ContentType.QR_TWO_LINES.value == "qr_two_lines"

    def test_has_qr(self) -> None:
        with_qr = {c for c in ContentType if has_qr(c)}
        assert with_qr == {
            ContentType.QR_ONLY,
            ContentType.QR_ONE_LINE,
            ContentType.QR_TWO_LINES,
            ContentType.QR_THREE_LINES,
            ContentType.QR_WITH_LISTING,
            ContentType.SPOOL_SWATCH,
            ContentType.SPOOL_CLASSIC,
            ContentType.SPOOL_TOWER,
            ContentType.SPOOL_LINE,
            ContentType.SPOOL_TWO_LINES,
            ContentType.SPOOL_BASIC,
        }

    def test_no_value_is_mapped_to_another(self) -> None:
        # #503: ``spool_swatch`` was an alias of Classic in 1.8.0 (#493); it is its own layout.
        assert not hasattr(content_type_module, "canonical")

    def test_is_spool_label_covers_the_three_values(self) -> None:
        assert {c for c in ContentType if is_spool_label(c)} == {
            ContentType.SPOOL_SWATCH,
            ContentType.SPOOL_CLASSIC,
            ContentType.SPOOL_TOWER,
            ContentType.SPOOL_LINE,
            ContentType.SPOOL_TWO_LINES,
            ContentType.SPOOL_BASIC,
        }

    def test_spool_kind_has_no_default(self) -> None:
        # Every member answers, each spool value with its own layout (#503). The match in
        # ``spool_kind`` has no wildcard branch, so a new member without a case fails mypy --strict.
        kinds = {member: spool_kind(member) for member in ContentType}
        assert kinds[ContentType.SPOOL_SWATCH] == "swatch"
        assert kinds[ContentType.SPOOL_CLASSIC] == "classic"
        assert kinds[ContentType.SPOOL_TOWER] == "tower"
        assert kinds[ContentType.SPOOL_LINE] == "line"
        assert kinds[ContentType.SPOOL_TWO_LINES] == "two_lines"
        assert kinds[ContentType.SPOOL_BASIC] == "basic"
        assert {m for m, k in kinds.items() if k is None} == {
            m for m in ContentType if not is_spool_label(m)
        }

    def test_spool_kind_source_has_no_wildcard_branch(self) -> None:
        import inspect
        import re

        source = inspect.getsource(spool_kind)
        assert not re.search(r"case\s+_\s*:", source)

    def test_content_type_description_names_the_three_spool_layouts(self) -> None:
        # The OpenAPI document, not the Python docstring, is what clients read.
        from app.main import app

        schema = app._app.openapi()
        description = str(schema["components"]["schemas"]["ContentType"]["description"])
        for value in ("spool_classic", "spool_tower", "spool_swatch"):
            assert value in description
        assert "deprecated" not in description.lower()
