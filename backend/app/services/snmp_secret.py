# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The SNMP community of a tape printer, sealed under D5 (#412, ADR 0017 amendment, D36).

``connection.snmp`` stores ``community_sealed``: a ``SecretBox`` token sealed with
``LABELYARD_SECRET_KEY``. The associated data names the printer id, so a token copied to another
printer's row does not open. Every reader opens it here. There is no plaintext fallback: a row
that still holds ``community`` (left by a failed migration) is refused like a token that does
not open.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from app.config import get_settings
from app.security.secret_box import SecretBox, UndecryptableSecret, secret_box_from_settings

DEFAULT_SNMP_COMMUNITY = "public"
"""The community of a printer that stores none (the SNMP default, as before #412)."""

SEALED_KEY = "community_sealed"
PLAINTEXT_KEY = "community"


def community_aad(printer_id: UUID) -> str:
    """The associated data of a printer's community token (D36): bound to the printer id."""
    return f"printers.{printer_id}.snmp.community"


def seal_community(box: SecretBox, printer_id: UUID, value: str) -> str:
    """A fresh token for *value* (a new nonce each call)."""
    return box.seal(value, aad=community_aad(printer_id))


def _snmp(connection: Mapping[str, Any] | None) -> Mapping[str, Any]:
    snmp = (connection or {}).get("snmp")
    return snmp if isinstance(snmp, Mapping) else {}


def stored_token(connection: Mapping[str, Any] | None) -> str | None:
    """The stored token, or ``None`` when the row has none."""
    token = _snmp(connection).get(SEALED_KEY)
    return token if isinstance(token, str) else None


def has_stored_community(connection: Mapping[str, Any] | None) -> bool:
    """True when the row stores a community in any form (a token, or a refused plaintext).

    ``community: null`` is no community, as in 1.7.x (which read it as ``public``).
    """
    snmp = _snmp(connection)
    return SEALED_KEY in snmp or snmp.get(PLAINTEXT_KEY) is not None


def open_community(box: SecretBox, printer_id: UUID, connection: Mapping[str, Any] | None) -> str:
    """The plaintext community of a stored connection.

    A token opens with the printer's associated data; no stored community (no key, or
    ``community: null``, which 1.7.x read as ``public`` and E2 leaves as it is) means ``public``.
    Raises ``UndecryptableSecret`` for a token that does not open and for a plaintext
    ``community`` key (no plaintext fallback). The exception never carries the value.
    """
    snmp = _snmp(connection)
    if SEALED_KEY in snmp:
        token = snmp[SEALED_KEY]
        if not isinstance(token, str):
            raise UndecryptableSecret("stored SNMP community token is malformed")
        return box.open(token, aad=community_aad(printer_id))
    if snmp.get(PLAINTEXT_KEY) is not None:  # ``null`` is no community, as in 1.7.x
        raise UndecryptableSecret("stored SNMP community is not sealed")
    return DEFAULT_SNMP_COMMUNITY


def default_box() -> SecretBox:
    """The hub's D5 box (``LABELYARD_SECRET_KEY`` of the settings)."""
    return secret_box_from_settings(get_settings())


def snmp_community(printer: Any, *, box: SecretBox | None = None) -> str:
    """The plaintext community of a ``Printer`` row (``open_community`` on its connection)."""
    return open_community(box or default_box(), printer.id, printer.connection)
