# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The browser-test control paths exist in the e2e app only (Plan 4, Task 1, C5).

``/__e2e/`` switches a fake printer's state without authentication. It is served by the ASGI
wrapper in ``tests/e2e_app.py`` and must never be reachable in the production app, nor may the
test tree end up in the container image.
"""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path

import pytest
from app.main import create_app

from tests.helpers.routes import iter_routes

pytestmark = pytest.mark.repo_guard

BACKEND = Path(__file__).resolve().parents[2]


def _paths(app: object) -> list[str]:
    inner = getattr(app, "_app", app)
    return [str(getattr(route, "path", "")) for route in iter_routes(inner.routes)]  # type: ignore[attr-defined]


def test_e2e_control_route_absent_in_production_app() -> None:
    paths = _paths(create_app())
    assert "/api/v1/admin/printers" in paths, "the walk must reach the included routers"
    assert [p for p in paths if p.startswith("/__e2e")] == []


REPO = BACKEND.parent
_BROAD_SOURCES = {".", "./", "backend", "backend/", "./backend", "./backend/", "backend/."}


def _copy_offenders(dockerfile: str, dockerignore: str) -> list[str]:
    """COPY and ADD lines that could bring the test tree into the image.

    A source with a ``tests`` path segment is always an offender. A broad source (the whole
    context or the whole ``backend/``) is one unless ``.dockerignore`` excludes ``backend/tests``;
    so is a glob that would match a ``tests`` directory (``backend/*``).
    """
    ignored = {line.strip().rstrip("/") for line in dockerignore.splitlines()}
    excluded = "backend/tests" in ignored or "**/tests" in ignored
    offenders = []
    for line in dockerfile.splitlines():
        if not re.match(r"\s*(COPY|ADD)\b", line, re.I):
            continue
        if re.search(r"\s--from=", line):
            continue  # a stage copy reads another stage, not the build context
        args = [a for a in line.split()[1:] if not a.startswith("--")]
        for source in args[:-1]:  # the last argument is the destination
            segments = source.strip("/").split("/")
            has_tests = "tests" in segments or "test" in segments
            globs_tests = any(
                fnmatch.fnmatchcase("tests", seg) for seg in segments if re.search(r"[*?\[]", seg)
            )
            if has_tests or ((source in _BROAD_SOURCES or globs_tests) and not excluded):
                offenders.append(line)
    return offenders


@pytest.mark.parametrize(
    ("dockerfile", "dockerignore", "bad"),
    [
        ("COPY backend/app/ ./app/", "", False),
        ("COPY backend/tests/ ./tests/", "backend/tests", True),
        ("COPY backend/ ./", "", True),
        ("COPY . .", "", True),
        ("ADD backend/ ./", "", True),
        ("COPY backend/* ./", "", True),
        ("COPY backend/* ./", "backend/tests\n", False),
        ("COPY backend/*.toml ./", "", False),
        ("ADD backend/app/ ./app/", "", False),
        ("COPY --chown=hub:hub backend/ ./", "backend/tests\n", False),
        ("COPY --from=builder /opt/venv /opt/venv", "", False),
        ("COPY --from=builder /build/* /x", "", False),
    ],
)
def test_copy_guard_flags_broad_and_test_sources(
    dockerfile: str, dockerignore: str, bad: bool
) -> None:
    assert bool(_copy_offenders(dockerfile, dockerignore)) is bad


def test_tests_never_copied_into_image() -> None:
    dockerfile = (BACKEND / "Dockerfile").read_text(encoding="utf-8")
    dockerignore = (REPO / ".dockerignore").read_text(encoding="utf-8")
    assert "COPY" in dockerfile, "the guard reads the wrong file"
    assert "backend/tests" in dockerignore.split(), ".dockerignore no longer excludes the tests"
    assert _copy_offenders(dockerfile, dockerignore) == []


@pytest.mark.asyncio
async def test_e2e_control_route_absent_by_request() -> None:
    """267-01: ask the production app the way a browser would, not only walk its route table.

    The route walk cannot see a catch-all or a middleware that answers ``/__e2e/``. The app
    from the production factory (its ASGI application; the lifespan wrapper only starts it)
    must not answer the control paths with the control JSON (``uri``/``state`` of the fake page
    printer, ``backends`` of the tape printers). Here, without the web bundle, it is a 404; in
    the image the SPA shell may answer instead, which is HTML and not the control JSON.
    """
    from httpx import ASGITransport, AsyncClient

    inner = create_app()._app  # type: ignore[attr-defined]
    async with AsyncClient(transport=ASGITransport(app=inner), base_url="http://t") as c:
        for method, path in (
            ("GET", "/__e2e/page-printer"),
            ("POST", "/__e2e/page-printer/state"),
            ("POST", "/__e2e/page-printer/reset"),
            ("POST", "/__e2e/tape-printer/state"),
            ("POST", "/__e2e/tape-printer/reset"),
        ):
            resp = await c.request(method, path, json={} if method == "POST" else None)
            where = f"{method} {path}: {resp.status_code} {resp.text[:120]}"
            assert resp.status_code != 200 or "text/html" in resp.headers["content-type"], where
            assert '"uri"' not in resp.text and '"backends"' not in resp.text, where


@pytest.mark.asyncio
async def test_e2e_control_route_absent_with_the_web_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T13 F5: the same requests with a web bundle, as in the image. The SPA catch-all answers
    the GET with the shell (HTML), never with the control JSON; the POSTs reach no handler."""
    from app.config import get_settings
    from httpx import ASGITransport, AsyncClient

    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><title>shell</title>", encoding="utf-8")
    monkeypatch.setenv("LABELYARD_WEB_DIST_DIR", str(dist))
    get_settings.cache_clear()
    try:
        inner = create_app()._app  # type: ignore[attr-defined]
        async with AsyncClient(transport=ASGITransport(app=inner), base_url="http://t") as c:
            shell = await c.get("/__e2e/page-printer")
            assert shell.status_code == 200, shell.text[:120]
            assert "text/html" in shell.headers["content-type"]
            assert "<title>shell</title>" in shell.text
            for path in (
                "/__e2e/page-printer/state",
                "/__e2e/page-printer/reset",
                "/__e2e/tape-printer/state",
                "/__e2e/tape-printer/reset",
            ):
                resp = await c.post(path, json={})
                where = f"POST {path}: {resp.status_code} {resp.text[:120]}"
                assert resp.status_code in (404, 405), where
                assert '"uri"' not in resp.text and '"backends"' not in resp.text, where
    finally:
        monkeypatch.delenv("LABELYARD_WEB_DIST_DIR")
        get_settings.cache_clear()
