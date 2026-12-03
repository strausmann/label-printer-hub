# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Phase 1i Sub-Task H (CA-2): BackendRouter.

Map printer_slug -> Backend-Instanz + PrintService-Instanz.
batch_dispatch ruft router.service_for(slug) auf (R4-A-C2-Fix: Volle Multi-Printer).

Phase 5 (#124): PrinterYAMLConfig und verwandte Klassen hierher verschoben —
PrinterConfigLoader (YAML-Parser) und printer_config.py (Schema-Datei) entfernt.
BackendRouter ist nun einziger Konsument dieser Laufzeit-Konfiguration.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.printer_backends.base import PrinterBackend
from app.printer_backends.brother_ql_backend import BrotherQLBackend
from app.printer_backends.ptouch_backend import PTouchBackend
from app.printer_models.registry import ModelRegistry

if TYPE_CHECKING:
    from app.services.print_service import PrintService


# ---------------------------------------------------------------------------
# Laufzeit-Konfigurationsmodelle (verschoben aus app/schemas/printer_config.py)
# ---------------------------------------------------------------------------


class PrinterConfigValidationError(ValueError):
    """Semantisch ungültige Drucker-Konfigurationswerte."""


class SNMPConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    discover: bool = True
    community: str = "public"


class QueueConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    timeout_s: int = 30


class CutDefaults(BaseModel):
    model_config = ConfigDict(extra="forbid")
    half_cut: bool = True
    cut_at_end: bool = True


class PrinterYAMLConfig(BaseModel):
    """Laufzeit-Drucker-Konfiguration.

    Wird aus DB-Printer-Rows gebaut (ab Phase 5, #124).
    """

    model_config = ConfigDict(extra="forbid")

    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    name: str
    backend: Literal["ptouch", "brother_ql"]
    model: str
    host: str
    port: int = 9100
    snmp: SNMPConfig = Field(default_factory=SNMPConfig)
    queue: QueueConfig = Field(default_factory=QueueConfig)
    cut_defaults: CutDefaults = Field(default_factory=CutDefaults)

    @model_validator(mode="after")
    def validate_cut_defaults_vs_backend(self) -> PrinterYAMLConfig:
        if self.cut_defaults.half_cut and (
            self.backend == "brother_ql" or not ModelRegistry.half_cut_supported(self.model)
        ):
            raise PrinterConfigValidationError(
                f"PrinterYAMLConfig '{self.slug}': cut_defaults.half_cut=True erfordert "
                f"half_cut_supported=True (nur Modelle mit Halbschnitt, nicht {self.model}). "
                f"Setze cut_defaults.half_cut=false."
            )
        return self


class UnknownBackendError(ValueError):
    """Raised when a PrinterYAMLConfig references an unknown backend string."""


class BackendRouter:
    def __init__(self, configs: list[PrinterYAMLConfig]) -> None:
        self._configs: dict[str, PrinterYAMLConfig] = {c.slug: c for c in configs}
        self._backends: dict[str, PrinterBackend] = {c.slug: self._build_one(c) for c in configs}
        # R4-A-C2-Fix: PrintService-Map, befüllt via register_service() im Lifespan.
        self._services: dict[str, PrintService] = {}

    def get(self, slug: str) -> PrinterBackend | None:
        return self._backends.get(slug)

    def all(self) -> list[PrinterBackend]:
        return list(self._backends.values())

    def config(self, slug: str) -> PrinterYAMLConfig | None:
        return self._configs.get(slug)

    def slugs(self) -> list[str]:
        return list(self._configs.keys())

    def register(self, cfg: PrinterYAMLConfig) -> None:
        """Add a printer at runtime (#224): build its backend under ``cfg.slug``.

        Raises ``ValueError`` when the slug is already registered (unregister it first).
        """
        if cfg.slug in self._configs:
            raise ValueError(f"Printer slug {cfg.slug!r} is already registered")
        backend = self._build_one(cfg)
        self._configs[cfg.slug] = cfg
        self._backends[cfg.slug] = backend

    def unregister(self, slug: str) -> None:
        """Drop a printer's config, backend and print service. An unknown slug is a no-op."""
        self._configs.pop(slug, None)
        self._backends.pop(slug, None)
        self._services.pop(slug, None)

    def register_service(self, slug: str, service: PrintService) -> None:
        """Registriert einen PrintService für einen Drucker-Slug.

        Wird vom Lifespan nach make_queue_printer() pro Drucker aufgerufen.
        """
        self._services[slug] = service

    def service_for(self, slug: str) -> PrintService:
        """Gibt den PrintService für einen Drucker-Slug zurück.

        Raises KeyError wenn der Slug unbekannt oder service noch nicht registriert.
        """
        try:
            return self._services[slug]
        except KeyError as err:
            raise KeyError(
                f"No PrintService registered for slug={slug!r}. "
                f"Known slugs: {list(self._services.keys())}"
            ) from err

    @staticmethod
    def _build_one(cfg: PrinterYAMLConfig) -> PrinterBackend:
        # The stored community reaches the backend, so the print preflight asks with the
        # same community as discovery (#296).
        community = cfg.snmp.community
        if cfg.backend == "ptouch":
            return PTouchBackend(
                host=cfg.host, port=cfg.port, model_id=cfg.model, community=community
            )
        if cfg.backend == "brother_ql":
            return BrotherQLBackend(
                host=cfg.host, port=cfg.port, model_id=cfg.model, community=community
            )
        raise UnknownBackendError(f"Unknown backend: {cfg.backend!r}")
