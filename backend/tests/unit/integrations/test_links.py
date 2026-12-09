# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The public web address of an integration (#247, ADR 0033): rebase, links, payloads, redaction.

All addresses are invented ``example.invalid`` hosts.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from app.auth.dependencies import AuthContext
from app.integrations.links import (
    qr_payload_for,
    rebase,
    rebased_job_payload,
    redact_for,
    redact_job_payload,
    web_link_for,
    withholds_code,
)
from app.schemas.label_data import LabelData
from app.settings_store import SETTINGS, InvalidSettingValueError
from app.settings_store.store import _validate

SNIPE = "http://snipe.internal.example.invalid"
SNIPE_WEB = "https://inventory.example.invalid/snipe"
GROCY = "http://grocy.internal.example.invalid:9283"


class _Settings:
    """The two settings ``links`` reads per integration, nothing else."""

    def __init__(self, values: dict[str, Any]) -> None:
        self._values = values

    def get(self, key: str) -> Any:
        return self._values.get(key, "")


def _settings(**web: str) -> _Settings:
    values: dict[str, Any] = {
        "integrations.snipeit.url": SNIPE,
        "integrations.grocy.url": GROCY,
    }
    for name, url in web.items():
        values[f"integrations.{name}.web_url"] = url
    return _Settings(values)


def _auth(scope: str) -> AuthContext:
    return AuthContext(source="api-key", scope=scope, api_key_id=uuid4(), ip="127.0.0.1")  # type: ignore[arg-type]


def _label(payload: str | None) -> LabelData:
    return LabelData(source_app="snipeit", title="Laptop", primary_id="A-1", qr_payload=payload)


# -- rebase -----------------------------------------------------------------------------


def test_rebase_onto_web_url() -> None:
    assert (
        rebase(f"{SNIPE}/hardware/42?x=1#top", SNIPE, "https://inventory.example.invalid")
        == "https://inventory.example.invalid/hardware/42?x=1#top"
    )


def test_web_url_with_path_prefix_keeps_the_prefix() -> None:
    assert (
        rebase(f"{SNIPE}/hardware/42", SNIPE, "https://inventory.example.invalid/snipe/")
        == "https://inventory.example.invalid/snipe/hardware/42"
    )


def test_trailing_slash_gives_no_double_slash() -> None:
    assert rebase(f"{SNIPE}/hardware/42", f"{SNIPE}/", f"{SNIPE_WEB}/") == (
        f"{SNIPE_WEB}/hardware/42"
    )
    assert rebase(SNIPE, f"{SNIPE}/", f"{SNIPE_WEB}/") == SNIPE_WEB


def test_base_prefix_needs_a_boundary() -> None:
    assert (
        rebase("http://h.example.invalid:8080/x", "http://h.example.invalid:80", SNIPE_WEB) is None
    )
    assert rebase(f"{SNIPE}evil/x", SNIPE, SNIPE_WEB) is None
    # The boundaries that do match: path, query, fragment and the end.
    assert rebase(f"{SNIPE}?q=1", SNIPE, SNIPE_WEB) == f"{SNIPE_WEB}?q=1"
    assert rebase(f"{SNIPE}#f", SNIPE, SNIPE_WEB) == f"{SNIPE_WEB}#f"


def test_payload_outside_the_internal_base_is_not_rewritten() -> None:
    assert rebase("https://elsewhere.example.invalid/hardware/42", SNIPE, SNIPE_WEB) is None
    settings = _settings(snipeit=SNIPE_WEB)
    other = "https://elsewhere.example.invalid/hardware/42"
    assert qr_payload_for("snipeit", "A-1", _label(other), settings) == other
    assert web_link_for("snipeit", other, settings) is None


def test_no_web_url_leaves_the_payload_unchanged() -> None:
    settings = _settings()
    payload = f"{SNIPE}/hardware/42"
    assert qr_payload_for("snipeit", "A-1", _label(payload), settings) == payload
    assert web_link_for("snipeit", payload, settings) is None


def test_web_url_set_rebases_the_printed_payload_and_the_link() -> None:
    settings = _settings(snipeit=SNIPE_WEB)
    payload = f"{SNIPE}/hardware/42"
    assert qr_payload_for("snipeit", "A-1", _label(payload), settings) == (
        f"{SNIPE_WEB}/hardware/42"
    )
    assert web_link_for("snipeit", payload, settings) == f"{SNIPE_WEB}/hardware/42"


def test_web_url_with_user_info_is_refused() -> None:
    with pytest.raises(InvalidSettingValueError):
        _validate(
            SETTINGS["integrations.snipeit.web_url"], "https://user:pw@inventory.example.invalid"
        )
    # An environment value bypasses the validator: it is not used at all.
    settings = _settings(snipeit="https://user:pw@inventory.example.invalid")
    payload = f"{SNIPE}/hardware/42"
    assert web_link_for("snipeit", payload, settings) is None
    assert qr_payload_for("snipeit", "A-1", _label(payload), settings) == payload


@pytest.mark.parametrize(
    "bad",
    ["ftp://inventory.example.invalid", "inventory.example.invalid", "https://" + "a" * 2050],
)
def test_web_url_must_be_a_short_http_url(bad: str) -> None:
    with pytest.raises(InvalidSettingValueError):
        _validate(SETTINGS["integrations.snipeit.web_url"], bad)
    assert web_link_for("snipeit", f"{SNIPE}/hardware/1", _settings(snipeit=bad)) is None


# -- redaction --------------------------------------------------------------------------


def test_redact_for_keeps_the_payload_for_admins() -> None:
    payload = f"{SNIPE}/hardware/42"
    assert redact_for(_auth("admin"), "snipeit", payload, _settings()) == payload


@pytest.mark.parametrize("scope", ["read", "print"])
def test_redact_for_non_admins(scope: str) -> None:
    payload = f"{SNIPE}/hardware/42"
    assert redact_for(_auth(scope), "snipeit", payload, _settings()) is None
    assert redact_for(_auth(scope), "snipeit", payload, _settings(snipeit=SNIPE_WEB)) == (
        f"{SNIPE_WEB}/hardware/42"
    )
    assert redact_for(_auth(scope), "snipeit", None, _settings()) is None


def test_redact_for_catches_an_internal_base_under_another_app_or_case() -> None:
    reader = _auth("read")
    # A manual label that carries Grocy's internal address.
    assert redact_for(reader, "manual", f"{GROCY}/product/7", _settings()) is None
    # Not at the start, other case: still the internal address.
    assert redact_for(reader, "manual", f"see {SNIPE.upper()}/x", _settings()) is None
    # Rebased, but the query still names the internal base.
    leaky = f"{SNIPE}/hardware/1?back={SNIPE}/"
    assert redact_for(reader, "snipeit", leaky, _settings(snipeit=SNIPE_WEB)) is None


def test_redact_for_keeps_payloads_without_an_internal_address() -> None:
    reader = _auth("read")
    assert redact_for(reader, "grocy", "grcy:p:7", _settings()) == "grcy:p:7"
    assert redact_for(reader, "manual", "https://example.invalid/x", _settings()) == (
        "https://example.invalid/x"
    )


def _job_payload() -> dict[str, Any]:
    return {
        "label_data": {
            "source_app": "manual",
            "qr_payload": f"{SNIPE}/locations/3",
            "items": [
                {"item": "A", "qr_payload": f"{SNIPE}/hardware/1"},
                {"item": "B", "qr_payload": None},
            ],
        },
        "detail": {
            "cells": [
                {
                    "cell": 1,
                    "label_data": {"source_app": "grocy", "qr_payload": f"{GROCY}/product/7"},
                }
            ],
            "id_cell": {
                "cell": 2,
                "label_data": {"source_app": "snipeit", "qr_payload": f"{SNIPE}/hardware/9"},
            },
        },
    }


def test_redact_job_payload_walks_every_nested_payload() -> None:
    original = _job_payload()
    out = redact_job_payload(_auth("read"), original, _settings(snipeit=SNIPE_WEB))
    assert out["label_data"]["qr_payload"] == f"{SNIPE_WEB}/locations/3"
    assert out["label_data"]["items"][0]["qr_payload"] == f"{SNIPE_WEB}/hardware/1"
    assert out["label_data"]["items"][1]["qr_payload"] is None
    assert out["detail"]["cells"][0]["label_data"]["qr_payload"] is None  # no Grocy web_url
    assert out["detail"]["id_cell"]["label_data"]["qr_payload"] == f"{SNIPE_WEB}/hardware/9"
    assert "internal" not in repr(out)
    # A copy: the stored payload is untouched.
    assert original == _job_payload()


def test_redact_job_payload_is_unchanged_for_admins() -> None:
    assert redact_job_payload(_auth("admin"), _job_payload(), _settings()) == _job_payload()


def test_redact_job_payload_tolerates_odd_shapes() -> None:
    odd: dict[str, Any] = {
        "label_data": "not a dict",
        "detail": {"cells": "nope", "id_cell": None},
    }
    assert redact_job_payload(_auth("read"), odd, _settings()) == odd
    assert redact_job_payload(_auth("read"), {}, _settings()) == {}


def test_withholds_code_is_true_for_a_code_a_non_admin_reads_as_null() -> None:
    label = {"source_app": "snipeit", "qr_payload": f"{SNIPE}/hardware/1"}
    assert withholds_code(_auth("print"), label, _settings()) is True  # no web address
    assert withholds_code(_auth("print"), label, _settings(snipeit=SNIPE_WEB)) is False  # rebased
    assert withholds_code(_auth("admin"), label, _settings()) is False  # an admin reads it as is


def test_withholds_code_counts_item_codes_and_ignores_empty_ones() -> None:
    items = {
        "source_app": "snipeit",
        "qr_payload": f"{SNIPE_WEB}/locations/3",
        "items": [
            {"qr_payload": f"{SNIPE_WEB}/hardware/1"},
            {"qr_payload": "http://elsewhere.example.invalid/2"},
        ],
    }
    assert withholds_code(_auth("print"), items, _settings(snipeit=SNIPE_WEB)) is True
    assert withholds_code(_auth("print"), {"source_app": "snipeit"}, _settings()) is False
    assert withholds_code(_auth("print"), {"source_app": "snipeit", "qr_payload": None}, None) is (
        False
    )  # nothing stored, nothing withheld
    assert (
        withholds_code(_auth("print"), {"source_app": "snipeit", "qr_payload": "x"}, None) is True
    )


def test_every_integration_name_is_safe_against_the_real_store() -> None:
    """Paperless has a base address but no web address: the store has no such key."""
    from app.settings_store import SettingsStore

    store = SettingsStore()
    reader = _auth("read")
    assert redact_for(reader, "paperless", "https://example.invalid/x", store) == (
        "https://example.invalid/x"
    )
    assert web_link_for("paperless", "https://example.invalid/x", store) is None


def test_preview_qr_for_follows_who_may_print() -> None:
    from app.integrations.links import preview_qr_for

    payload = f"{SNIPE}/hardware/42"
    assert preview_qr_for(_auth("print"), "snipeit", payload, _settings()) == (payload, False)
    assert preview_qr_for(_auth("admin"), "snipeit", payload, _settings()) == (payload, False)
    sso = AuthContext(source="pangolin-sso", scope="read", api_key_id=None, ip="127.0.0.1")
    assert preview_qr_for(sso, "snipeit", payload, _settings()) == (payload, False)
    shown, withheld = preview_qr_for(_auth("read"), "snipeit", payload, _settings())
    assert (shown, withheld) == ("x" * len(payload), True)
    web = preview_qr_for(_auth("read"), "snipeit", payload, _settings(snipeit=SNIPE_WEB))
    assert web == (f"{SNIPE_WEB}/hardware/42", False)
    assert preview_qr_for(_auth("read"), "snipeit", None, _settings()) == (None, False)


def test_a_base_that_is_its_own_web_address_is_public() -> None:
    """Codex P2: ``url`` and ``web_url`` the same address: that address is not internal."""
    public = "https://inventory.example.invalid"
    settings = _Settings(
        {"integrations.snipeit.url": public, "integrations.snipeit.web_url": f"{public}/"}
    )
    payload = f"{public}/hardware/42"
    assert web_link_for("snipeit", payload, settings) == payload
    assert redact_for(_auth("read"), "snipeit", payload, settings) == payload
    # Another integration's internal base still counts.
    leaky = _Settings({**settings._values, "integrations.grocy.url": GROCY})
    assert redact_for(_auth("read"), "manual", f"{GROCY}/product/1", leaky) is None


def test_a_web_address_under_the_internal_base_is_not_rebased_twice() -> None:
    """Codex P2: ``web_url`` nested under ``url``: a printed (public) payload stays as it is."""
    base = "https://example.invalid"
    web = f"{base}/inventory"
    settings = _Settings({"integrations.snipeit.url": base, "integrations.snipeit.web_url": web})
    printed = qr_payload_for("snipeit", "A-1", _label(f"{base}/hardware/42"), settings)
    assert printed == f"{web}/hardware/42"
    assert redact_for(_auth("read"), "snipeit", printed, settings) == printed
    # A payload under the internal base but not under the web address is still rebased once.
    assert redact_for(_auth("read"), "snipeit", f"{base}/hardware/42", settings) == printed
    # The public prefix does not excuse an internal address after it.
    assert (
        redact_for(
            _auth("read"),
            "snipeit",
            f"{web}/x?next={GROCY}",
            _Settings({**settings._values, "integrations.grocy.url": GROCY}),
        )
        is None
    )


# -- fix round 1 ------------------------------------------------------------------------


def test_stored_payload_after_a_base_change_is_null_for_non_admins() -> None:
    """A job printed under an old base names no current base: not trusted, answered null."""
    old = "http://old-snipe.internal.example.invalid/hardware/42"
    assert redact_for(_auth("read"), "snipeit", old, _settings()) is None
    assert redact_for(_auth("read"), "snipeit", old, _settings(snipeit=SNIPE_WEB)) is None
    # An older web form after the web address moved is not current either.
    moved = "https://old-inventory.example.invalid/hardware/42"
    assert redact_for(_auth("read"), "snipeit", moved, _settings(snipeit=SNIPE_WEB)) is None
    assert redact_for(_auth("admin"), "snipeit", old, _settings()) == old


def test_stored_payload_of_a_cleared_integration_is_null() -> None:
    cleared = _Settings({"integrations.grocy.url": GROCY})  # Snipe-IT has no base any more
    payload = f"{SNIPE}/hardware/42"
    assert redact_for(_auth("read"), "snipeit", payload, cleared) is None


def test_grocy_codes_and_manual_labels_keep_their_payload() -> None:
    reader = _auth("read")
    assert redact_for(reader, "grocy", "grcy:p:7", _settings()) == "grcy:p:7"
    assert redact_for(reader, "manual", "https://example.invalid/m", _settings()) == (
        "https://example.invalid/m"
    )
    assert redact_for(reader, "hub", "https://hub.example.invalid/s/AT1-0001", _settings()) == (
        "https://hub.example.invalid/s/AT1-0001"
    )


@pytest.mark.parametrize(
    "bad",
    [
        "https://pub.example.invalid/?a=1",
        "https://pub.example.invalid/#f",
        "https://pub.example.invalid?",
    ],
)
def test_web_url_with_query_or_fragment_is_refused(bad: str) -> None:
    with pytest.raises(InvalidSettingValueError):
        _validate(SETTINGS["integrations.snipeit.web_url"], bad)
    assert web_link_for("snipeit", f"{SNIPE}/hardware/1", _settings(snipeit=bad)) is None


def test_environment_web_url_loses_every_trailing_slash() -> None:
    settings = _settings(snipeit="https://pub.example.invalid//")
    assert web_link_for("snipeit", f"{SNIPE}/hardware/1", settings) == (
        "https://pub.example.invalid/hardware/1"
    )


@pytest.mark.parametrize(
    "payload",
    [
        "http://x@snipe.internal.example.invalid/h",
        "http://snipe%2Einternal%2Eexample%2Einvalid/h",
        "https://ok.example.invalid/?u=http%3A%2F%2Fsnipe.internal.example.invalid%2Fh",
        "http://SNIPE.internal.example.invalid./h",
        "http://snipe.internal.example.invalid:8443/h",
    ],
)
def test_internal_host_is_found_in_every_spelling(payload: str) -> None:
    assert redact_for(_auth("read"), "manual", payload, _settings()) is None


def test_unicode_and_punycode_hosts_are_the_same_host() -> None:
    uni = _Settings({"integrations.snipeit.url": "http://bücher.internal.example.invalid"})
    puny = _Settings({"integrations.snipeit.url": "http://xn--bcher-kva.internal.example.invalid"})
    reader = _auth("read")
    assert (
        redact_for(reader, "manual", "http://xn--bcher-kva.internal.example.invalid/x", uni) is None
    )
    assert redact_for(reader, "manual", "http://bücher.internal.example.invalid/x", puny) is None


def test_the_longer_prefix_wins() -> None:
    """The internal base lies under the web host: a payload under it is internal, not public."""
    settings = _Settings(
        {
            "integrations.snipeit.url": "https://inv.example.invalid/internal-api",
            "integrations.snipeit.web_url": "https://inv.example.invalid",
        }
    )
    payload = "https://inv.example.invalid/internal-api/hardware/1"
    assert redact_for(_auth("read"), "snipeit", payload, settings) == (
        "https://inv.example.invalid/hardware/1"
    )


def test_a_bracketed_ipv6_host_is_found() -> None:
    """Codex P2: an IPv6 base host (``[fd00::1]``) is found on another port, too."""
    settings = _Settings({"integrations.snipeit.url": "http://[fd00::1]:8080"})
    reader = _auth("read")
    assert redact_for(reader, "manual", "http://[fd00::1]:9090/hardware/1", settings) is None
    assert redact_for(reader, "manual", "http://u@[FD00::1]/x", settings) is None


# -- fix round 2 ------------------------------------------------------------------------


def test_redacting_a_job_builds_the_markers_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """A job with 400 cells and listing rows: the settings are read into markers once per job,
    not once per code (a read key's job list must not stall the event loop)."""
    from app.integrations import links

    calls = 0
    original = links._build_context

    def counting(settings: Any) -> Any:
        nonlocal calls
        calls += 1
        return original(settings)

    monkeypatch.setattr(links, "_build_context", counting)
    cell = {"label_data": {"source_app": "snipeit", "qr_payload": f"{SNIPE}/hardware/1"}}
    payload = {
        "label_data": {
            "source_app": "manual",
            "qr_payload": f"{SNIPE}/locations/1",
            "items": [{"item": str(i), "qr_payload": f"{GROCY}/product/{i}"} for i in range(50)],
        },
        "detail": {"cells": [dict(cell, cell=i) for i in range(400)], "id_cell": cell},
    }
    out = redact_job_payload(_auth("read"), payload, _settings(snipeit=SNIPE_WEB))
    assert out["detail"]["cells"][399]["label_data"]["qr_payload"] == f"{SNIPE_WEB}/hardware/1"
    assert calls == 1
    calls = 0
    redact_for(_auth("read"), "snipeit", f"{SNIPE}/hardware/1", _settings())
    assert calls == 1  # the single-code API builds its own context


@pytest.mark.parametrize("after", ["&y=1", ",", ";", '"', "'", ")", " next"])
def test_internal_host_followed_by_a_separator_is_found(after: str) -> None:
    payload = f"https://ok.example.invalid/?u=https://snipe.internal.example.invalid{after}"
    assert redact_for(_auth("read"), "manual", payload, _settings()) is None


# -- the link and the preview of a stored cell label (#248) -------------------------------


def test_cell_link_rebases_a_stored_internal_code() -> None:
    from app.integrations.links import cell_link_for

    settings = _settings(snipeit=SNIPE_WEB)
    assert cell_link_for("snipeit", SNIPE + "/hardware/42", settings) == (
        SNIPE_WEB + "/hardware/42"
    )


def test_cell_link_keeps_a_code_printed_in_web_form() -> None:
    """I1: once ``web_url`` is set, the printed (stored) code is already the public link."""
    from app.integrations.links import cell_link_for

    settings = _settings(snipeit=SNIPE_WEB)
    assert cell_link_for("snipeit", SNIPE_WEB + "/hardware/42", settings) == (
        SNIPE_WEB + "/hardware/42"
    )


@pytest.mark.parametrize(
    "stored",
    [
        SNIPE + "/hardware/42?back=" + SNIPE + "/x",  # rebased, but the query names the base
        SNIPE_WEB + "/hardware/42?back=" + SNIPE + "/x",  # web form with an internal host
        SNIPE_WEB + "/hardware/42?back=http%3A%2F%2Fsnipe.internal.example.invalid%2Fx",
    ],
)
def test_cell_link_never_names_an_internal_address(stored: str) -> None:
    """I2: the link passes the same internal-address check as ``qr_payload``."""
    from app.integrations.links import cell_link_for

    assert cell_link_for("snipeit", stored, _settings(snipeit=SNIPE_WEB)) is None


def test_cell_link_is_none_without_a_web_address_or_for_other_codes() -> None:
    from app.integrations.links import cell_link_for

    assert cell_link_for("snipeit", SNIPE + "/hardware/42", _settings()) is None
    web = _settings(snipeit=SNIPE_WEB)
    assert cell_link_for("snipeit", "https://other.example.invalid/x", web) is None
    assert cell_link_for("manual", SNIPE_WEB + "/hardware/42", web) is None
    assert cell_link_for("snipeit", None, web) is None


def test_preview_label_data_redacts_every_code_for_a_read_key() -> None:
    """The preview draws only ``qr_payload``; the listing rows are redacted all the same."""
    from app.integrations.links import preview_label_data

    data = {
        "source_app": "snipeit",
        "primary_id": "Shelf 1",
        "qr_payload": SNIPE + "/locations/3",
        "items": [{"item": "A", "qr_payload": SNIPE + "/hardware/1"}],
    }
    settings = _settings(snipeit=SNIPE_WEB)

    read = preview_label_data(_auth("read"), data, settings)
    printer = preview_label_data(_auth("print"), data, settings)

    assert read["qr_payload"] == SNIPE_WEB + "/locations/3"
    assert read["items"][0]["qr_payload"] == SNIPE_WEB + "/hardware/1"
    assert printer == data  # a print key could print it and read the paper
    assert data["items"][0]["qr_payload"] == SNIPE + "/hardware/1"  # the stored label stays
    # without a web address the read key's code is a stand-in of the same size, rows are null
    bare = preview_label_data(_auth("read"), data, _settings())
    assert bare["qr_payload"] == "x" * len(SNIPE + "/locations/3")
    assert bare["items"][0]["qr_payload"] is None


def test_cell_link_rebases_an_internal_base_below_the_web_address() -> None:
    """N1 (re-review of #461): the internal base is a path under the web address. The longer
    prefix is internal: the old code is rebased, it never comes back as it was."""
    from app.integrations.links import cell_link_for

    internal = SNIPE_WEB + "/internal-api"
    settings = _Settings(
        {"integrations.snipeit.url": internal, "integrations.snipeit.web_url": SNIPE_WEB}
    )
    link = cell_link_for("snipeit", internal + "/hardware/42", settings)
    assert link == SNIPE_WEB + "/hardware/42"
    assert "internal-api" not in (link or "")
    # a code printed in web form after the address was set stays as it is
    assert cell_link_for("snipeit", SNIPE_WEB + "/hardware/42", settings) == (
        SNIPE_WEB + "/hardware/42"
    )


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        # a host that only ends like the internal one is not under it
        ("http://snipe.internal.example.invalid.evil.invalid/hardware/42", None),
        # another port is another base
        ("http://snipe.internal.example.invalid:8080/hardware/42", None),
        # a sibling path of the web address is not under it
        ("https://inventory.example.invalid/snipe-other/hardware/42", None),
        # the internal host in the query of a web-form code
        (SNIPE_WEB + "/hardware/42?next=" + SNIPE + "/x", None),
        # the plain cases stay correct
        (SNIPE + "/hardware/42", SNIPE_WEB + "/hardware/42"),
        (SNIPE_WEB + "/hardware/42", SNIPE_WEB + "/hardware/42"),
    ],
)
def test_cell_link_safe_variants(stored: str, expected: str | None) -> None:
    from app.integrations.links import cell_link_for

    assert cell_link_for("snipeit", stored, _settings(snipeit=SNIPE_WEB)) == expected


# -- a bare host inside a query value (whole-branch review 1.8.0, M7) ----------------------


GROCY_WEB = "https://grocy.example.invalid"


@pytest.mark.parametrize(
    "value",
    [
        "grocy.internal.example.invalid:9283/y",
        "grocy.internal.example.invalid/y",
        "http://grocy.internal.example.invalid:9283/y",
        "grocy.internal.example.invalid",
    ],
)
@pytest.mark.parametrize("separator", ["?next=", "?a=1&next=", "?"])
def test_a_bare_internal_host_in_a_query_value_is_found(separator: str, value: str) -> None:
    """With or without a scheme, an internal host that starts a query value is internal."""
    payload = f"{GROCY_WEB}/x{separator}{value}"
    settings = _settings(grocy=GROCY_WEB)
    assert redact_for(_auth("read"), "grocy", payload, settings) is None
    assert redact_for(_auth("read"), "manual", payload, settings) is None


@pytest.mark.parametrize(
    "value",
    [
        "grocy.example.invalid/y",  # the public web host
        "my-grocy.internal.example.invalid/y",  # another host that ends with the internal one
        "grocy.internal.example.invalid.public.example.invalid/y",  # a longer public host
        "shop.example.invalid:9283/y",
    ],
)
def test_a_public_host_in_a_query_value_stays(value: str) -> None:
    payload = f"{GROCY_WEB}/x?next={value}"
    assert redact_for(_auth("read"), "grocy", payload, _settings(grocy=GROCY_WEB)) == payload


@pytest.mark.parametrize(
    "tail",
    [
        "#grocy.internal.example.invalid:9283/y",  # a fragment
        "?next=a,grocy.internal.example.invalid/y",  # a comma list
        "/go/grocy.internal.example.invalid:9283/y",  # a path segment
        "?next=x;grocy.internal.example.invalid",  # a ; separator
        "/go/(grocy.internal.example.invalid)",  # in brackets
    ],
)
def test_a_bare_internal_host_after_any_non_host_character_is_found(tail: str) -> None:
    """Re-review of #469, R1: not a list of separators but a boundary. The internal host counts
    wherever the character before it cannot be part of a host name."""
    payload = f"{GROCY_WEB}/x{tail}"
    assert redact_for(_auth("read"), "grocy", payload, _settings(grocy=GROCY_WEB)) is None


@pytest.mark.parametrize(
    "tail",
    [
        "/go/my-grocy.internal.example.invalid/y",  # another host that ends with it
        "/go/sub.grocy.internal.example.invalid/y",  # a subdomain is another host
        "#xgrocy.internal.example.invalid",  # a longer label
        "/grocy.internal.example.invalid.public.example.invalid/y",  # a longer public host
    ],
)
def test_a_host_that_only_contains_the_internal_one_stays(tail: str) -> None:
    payload = f"{GROCY_WEB}/x{tail}"
    assert redact_for(_auth("read"), "grocy", payload, _settings(grocy=GROCY_WEB)) == payload


# -- a single-word internal host (a Compose service name), re-review round 2 of #469, N2 ------


def _grocy(internal: str, web: str = GROCY_WEB) -> _Settings:
    return _Settings({"integrations.grocy.url": internal, "integrations.grocy.web_url": web})


@pytest.mark.parametrize(
    ("internal", "payload"),
    [
        ("http://api:8000", f"{GROCY_WEB}/api/objects/products/12"),
        ("http://web", f"{GROCY_WEB}/web/product/12"),
        ("http://grocy:9283", f"{GROCY_WEB}/x#grocy"),
        ("http://app", f"{GROCY_WEB}/x?next=a,app"),
    ],
)
def test_a_word_that_names_a_service_host_stays_in_a_public_link(
    internal: str, payload: str
) -> None:
    """A single-word host is an ordinary word in a path, a fragment or a list: the public link
    stays. Only a URL form (``//host``, ``user@host``) or the word with a port betrays it."""
    assert redact_for(_auth("read"), "grocy", payload, _grocy(internal)) == payload


@pytest.mark.parametrize(
    "payload",
    [
        f"{GROCY_WEB}/x?next=api:8000/x",  # the word with its port
        f"{GROCY_WEB}/go/api:8000/x",
        f"{GROCY_WEB}/x#api:8000",
        f"{GROCY_WEB}/x?u=http://api/y",  # after //
        f"{GROCY_WEB}/x?u=user@api/y",  # user info
    ],
)
def test_a_service_host_in_url_form_or_with_its_port_is_found(payload: str) -> None:
    assert redact_for(_auth("read"), "grocy", payload, _grocy("http://api:8000")) is None


@pytest.mark.parametrize(
    "tail",
    ["#192.0.2.5:9283/y", "?next=a,192.0.2.5/y", "/go/192.0.2.5/y", "#192.0.2.5"],
)
def test_an_internal_ip_address_after_any_non_host_character_is_found(tail: str) -> None:
    settings = _grocy("http://192.0.2.5:9283")
    assert redact_for(_auth("read"), "grocy", f"{GROCY_WEB}/x{tail}", settings) is None
    longer = f"{GROCY_WEB}/x/go/1192.0.2.5/y"  # another address that ends with it
    assert redact_for(_auth("read"), "grocy", longer, settings) == longer


# -- retry: a stored code follows a web address set later (audit 1.8.0 run 1, R1-3) -----


def test_a_retry_rebases_the_stored_internal_codes_of_a_looked_up_item() -> None:
    """A job stored before ``web_url`` was set holds the internal code; its retry prints the
    code a first print would print now (ADR 0033). Every place a label sits is walked, like the
    redaction does; labels that are no looked-up item (``manual``) and integrations without a
    web address are left as they are."""
    original = _job_payload()
    original["label_data"]["source_app"] = "snipeit"
    out = rebased_job_payload(original, _settings(snipeit=SNIPE_WEB))
    assert out["label_data"]["qr_payload"] == f"{SNIPE_WEB}/locations/3"
    assert out["label_data"]["items"][0]["qr_payload"] == f"{SNIPE_WEB}/hardware/1"
    assert out["label_data"]["items"][1]["qr_payload"] is None
    assert out["detail"]["id_cell"]["label_data"]["qr_payload"] == f"{SNIPE_WEB}/hardware/9"
    # Grocy has no web address here: its code stays as stored (a retry never blanks a code).
    assert out["detail"]["cells"][0]["label_data"]["qr_payload"] == f"{GROCY}/product/7"
    assert original["detail"]["id_cell"]["label_data"]["qr_payload"] == f"{SNIPE}/hardware/9"


def test_a_retry_leaves_other_labels_and_other_codes_alone() -> None:
    payload = _job_payload()  # the tape label is ``manual``: its code is the client's own
    assert (
        rebased_job_payload(payload, _settings(snipeit=SNIPE_WEB))["label_data"]
        == (payload["label_data"])
    )
    grocy = {"label_data": {"source_app": "grocy", "qr_payload": "grcy:p:7"}}
    assert rebased_job_payload(grocy, _settings(grocy="https://pantry.example.invalid")) == grocy
    assert rebased_job_payload(payload, None) == payload
    assert rebased_job_payload(payload, _settings()) == payload  # no web address at all


def test_a_retry_does_not_rebase_a_code_that_is_already_public() -> None:
    """The web address lies under the internal base: a code printed in web form is public and
    stays; one under the base only is rebased once."""
    base = "https://example.invalid"
    web = f"{base}/inventory"
    settings = _Settings({"integrations.snipeit.url": base, "integrations.snipeit.web_url": web})

    def stored(code: str) -> dict[str, Any]:
        return {"label_data": {"source_app": "snipeit", "qr_payload": code}}

    assert rebased_job_payload(stored(f"{web}/hardware/42"), settings) == stored(
        f"{web}/hardware/42"
    )
    assert rebased_job_payload(stored(f"{base}/hardware/42"), settings) == stored(
        f"{web}/hardware/42"
    )


def test_a_retry_tolerates_odd_shapes() -> None:
    odd: dict[str, Any] = {
        "label_data": "not a dict",
        "detail": {"cells": "nope", "id_cell": None},
    }
    assert rebased_job_payload(odd, _settings(snipeit=SNIPE_WEB)) == odd
    assert rebased_job_payload({}, _settings(snipeit=SNIPE_WEB)) == {}


def test_a_retry_rebases_item_rows_of_a_label_without_its_own_code() -> None:
    """A listing label may carry codes on its rows only; rows that are no dicts, rows without a
    code and cells that are no dicts are skipped, the rest is rebased."""
    payload: dict[str, Any] = {
        "label_data": {
            "source_app": "snipeit",
            "items": [
                {"item": "A", "qr_payload": f"{SNIPE}/hardware/1"},
                {"item": "B"},
                "not a row",
            ],
        },
        "detail": {"cells": ["not a cell", {"cell": 1, "label_data": None}], "id_cell": None},
    }
    out = rebased_job_payload(payload, _settings(snipeit=SNIPE_WEB))
    assert out["label_data"]["items"] == [
        {"item": "A", "qr_payload": f"{SNIPE_WEB}/hardware/1"},
        {"item": "B"},
        "not a row",
    ]
    assert "qr_payload" not in out["label_data"]
    assert out["detail"] == payload["detail"]


def test_a_retry_keeps_a_code_that_is_no_string_and_a_label_with_odd_items() -> None:
    payload: dict[str, Any] = {
        "label_data": {"source_app": "snipeit", "qr_payload": None, "items": "nope"}
    }
    assert rebased_job_payload(payload, _settings(snipeit=SNIPE_WEB)) == payload
