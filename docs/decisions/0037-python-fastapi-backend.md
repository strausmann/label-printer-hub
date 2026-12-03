<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0037 — The backend is Python with FastAPI and drives printers through existing libraries

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** none
- **Applies to:** `backend/` (all modules), `backend/pyproject.toml`, the CI quality gates in `.github/workflows/ci.yml`
- **Supersedes:** 0002
- **Related:** 0045 (OpenAPI contract), 0047 (one process serves the UI), 0048 (React UI), 0038 (printer model drivers), 0050 (IPP client)

## Decision

1. The backend is written in **Python 3.12 or newer** (`requires-python = ">=3.12"`) on **FastAPI** with `uvicorn`, asyncio-native end to end: the print queue, the status probes and the SSE endpoint run on the event loop.
2. State is stored in SQLite through **SQLModel** (Pydantic + SQLAlchemy) and `aiosqlite`; schema changes are Alembic migrations.
3. We do not re-implement Brother raster encoding or SNMP. The raster bytes of a tape label come from **`brother-ql-next`** (the maintained fork of `brother_ql`; the import name stays `brother_ql`) for the QL series and from **`ptouch`** for the PT series; SNMP uses **`pysnmp` 6.2 or newer** with its asyncio API. Page printers use the hub's own IPP client (0050), not a library.
4. FastAPI's generated OpenAPI document is the API contract; the React UI consumes it (0045, 0048).
5. Type checking and linting are blocking CI gates: `mypy --strict` on `app/`, `ruff check` and `ruff format --check`. Tests run with `pytest` in asyncio auto mode (HTTP mocked with `respx`); CI fails below 80 % line coverage.

## Context

The backend talks to Brother label printers (raw raster bytes on TCP/9100, SNMP for status, IPP for page printers), runs a persistent asyncio print queue per printer and exposes a JSON and server-sent-events API. Mature Python libraries already encode the Brother raster formats and speak SNMP; no equivalent exists in Go or Node. FastAPI generates the OpenAPI contract the UI is typed against.

## Rejected alternatives

- Go for the whole backend: no Brother raster library, so either a port or a Python helper process, both worse than using Python.
- Node.js backend: shares types with a UI but has no mature Brother libraries and does not match the maintainer's stack.

## Consequences

- The runtime image is a multi-stage `python:3.12-slim-bookworm` build; it is larger than a Go binary would be (accepted).
- A model or backend library change (for example a new `brother-ql-next` minor) is a dependency decision: `backend/pyproject.toml` pins `brother-ql-next` to `>=0.12.0,<0.13` and `reportlab` to one minor.
- The licence consequences of these libraries are recorded in ADR 0031 and `THIRD_PARTY_NOTICES.md`.

## Enforced by

CI steps "Ruff lint", "Ruff format check", "Mypy (strict, blocking)" and "Tests" (`--cov-fail-under=80`) in `.github/workflows/ci.yml`; `backend/tests/unit/test_licence_metadata.py::test_notices_name_copyleft_dependencies` (names `brother_ql_next` and `ptouch`). The language and framework choice itself is not enforced.

## Revisit when

A printer family appears whose only maintained driver is not Python, or the asyncio queue and probes cannot serve the number of printers a single hub is run with (today a handful).

## References

- Supersedes ADR 0002, which holds the history (original 2026-05-10 decision; amendment 2026-11-21: library fork `brother-ql-next`, React UI instead of the Go frontend).
- Issue [#1](https://github.com/strausmann/labelyard/issues/1), [#256](https://github.com/strausmann/labelyard/issues/256) (QL library fork; hardware check still open).
