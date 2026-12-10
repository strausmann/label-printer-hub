# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The project's own licence is stated the same way everywhere it is stated."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from pathlib import Path

import pytest

pytestmark = pytest.mark.repo_guard

REPO_ROOT = Path(__file__).resolve().parents[3]
SPDX = "AGPL-3.0-or-later"
# The verbatim https://www.gnu.org/licenses/agpl-3.0.txt, 661 lines.
AGPL_TEXT_SHA256 = "0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0"
SUPPLY_CHAIN_DOC = "docs/supply-chain.md"
# The certificate identity users verify against (#311): the image workflow of this repository,
# under the old and the new repository name, on the refs the workflow signs from (the same list
# as SIGNED_REFS in test_release_workflows.py). The old name stays plain, so users can copy the
# command; scripts/brand_guard.py allows exactly this `(old|labelyard)` group in these commands.
COSIGN_IDENTITY_REGEXP = (
    r"^https://github\.com/strausmann/(Label-Printer-Hub|labelyard)"
    r"/\.github/workflows/docker-publish\.yml@refs/(heads/main|heads/milestone/[0-9]+\.[0-9]+\.(0|x))$"
)
# The exact identity for releases after the rename (they are signed from main).
COSIGN_RELEASE_IDENTITY = (
    "https://github.com/strausmann/labelyard/.github/workflows/docker-publish.yml@refs/heads/main"
)


def _read(relative: str) -> str:
    return (REPO_ROOT / relative).read_text(encoding="utf-8")


def test_license_file_is_agpl() -> None:
    raw = (REPO_ROOT / "LICENSE").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == AGPL_TEXT_SHA256
    assert len(raw.decode("utf-8").splitlines()) == 661


def test_package_metadata() -> None:
    project = tomllib.loads(_read("backend/pyproject.toml"))["project"]
    assert project["license"] == SPDX
    # A leftover classifier would contradict the expression.
    assert not [c for c in project.get("classifiers", []) if c.startswith("License ::")]
    for manifest in ("package.json", "frontend/package.json"):
        assert json.loads(_read(manifest))["license"] == SPDX, manifest


def test_image_labels_and_licence_file() -> None:
    dockerfile = _read("backend/Dockerfile")
    assert f'org.opencontainers.image.licenses="{SPDX}"' in dockerfile
    assert "COPY --chown=hub:hub LICENSE /opt/app/LICENSE" in dockerfile
    assert "COPY --chown=hub:hub LICENSE /opt/app/web/licenses/agpl-3.0.txt" in dockerfile
    workflow = _read(".github/workflows/docker-publish.yml")
    assert workflow.count(f"licenses={SPDX}") == 2
    assert "licenses=MIT" not in workflow


def test_readme_states_licence_history() -> None:
    readme = _read("README.md")
    assert SPDX in readme
    assert re.search(
        r"Releases up to and including \d+\.\d+\.\d+ are MIT; "
        r"from 1\.1\.0 on AGPL-3\.0-or-later",
        readme,
    )
    assert "HUB_REPO_URL" in readme
    trademarks = _read("docs/policies/trademarks.md")
    for name, text in (("README.md", readme), ("trademarks.md", trademarks)):
        assert "fair use" not in text.lower(), name
        assert "MIT license" not in text, name


def test_notices_name_copyleft_dependencies() -> None:
    notices = _read("THIRD_PARTY_NOTICES.md")
    for needle in (
        "brother_ql_next",
        "GPL-3.0-only",
        "ptouch",
        "LGPL-2.1-or-later",
        "/licenses/backend.json",
        "/licenses/frontend.json",
        "/frontend.cdx.json",
        "/opt/app/LICENSE",
        "/usr/share/doc",
    ):
        assert needle in notices, needle
    # The generated lists replaced the promise of a future list.
    assert "is tracked in" not in notices
    # Every operating system package the runtime stage installs is named.
    dockerfile = _read("backend/Dockerfile")
    runtime = dockerfile.split("# Minimal runtime deps:", 1)[1]
    install = runtime.split("apt-get install -y --no-install-recommends", 1)[1].split("&&", 1)[0]
    packages = install.replace("\\", " ").split()
    assert packages, "no runtime packages found in the Dockerfile"
    for package in packages:
        assert f"`{package}`" in notices, package


def test_cosign_identity_regexp() -> None:
    rule = re.compile(COSIGN_IDENTITY_REGEXP)
    old = "Label-Printer-Hu" + "b"
    prefix = "https://github.com/strausmann/{repo}/.github/workflows/docker-publish.yml@"
    signed = (
        "refs/heads/main",
        "refs/heads/milestone/1.6.0",
        "refs/heads/milestone/2.0.0",
        "refs/heads/milestone/1.5.x",
    )
    for repo in (old, "labelyard"):
        for ref in signed:
            identity = prefix.format(repo=repo) + ref
            assert rule.match(identity), identity
    unsigned = (
        "refs/heads/feat/x",
        "refs/heads/main-x",
        "refs/heads/milestone/1.6.1",
        "refs/heads/milestone/1.6.0/x",
        "refs/heads/mainx",
        # Tags are not a publishing ref (no tag ruleset; releases are built on main).
        "refs/tags/v1.6.0",
        "refs/tags/v1.6.0-rc.1",
        "refs/tags/v1.6",
        "refs/tags/1.6.0",
        "refs/pull/1/merge",
    )
    for ref in unsigned:
        identity = prefix.format(repo="labelyard") + ref
        assert not rule.match(identity), identity
    for identity in (
        "https://github.com/strausmann/labelyard/.github/workflows/release.yml@refs/heads/main",
        "https://github.com/someone-else/labelyard/.github/workflows/docker-publish.yml@refs/heads/main",
        "https://github.com/strausmann/labelyard-fork/.github/workflows/docker-publish.yml@refs/heads/main",
    ):
        assert not rule.match(identity), identity


def test_supply_chain_doc() -> None:
    doc = _read(SUPPLY_CHAIN_DOC)
    for needle in (
        "imagetools inspect",
        '{{ json (index .SBOM "linux/amd64").SPDX }}',
        '{{ json (index .Provenance "linux/amd64").SLSA }}',
        "linux/arm64",
        "--select-catalogers +sbom-cataloger",
        "frontend.cdx.json",
        ".cdx.json",
        "licence-policy.yml",
        "/usr/share/doc",
        "cosign verify",
        "token.actions.githubusercontent.com",
        COSIGN_IDENTITY_REGEXP,
        "--certificate-oidc-issuer",
        "--certificate-github-workflow-ref",
    ):
        assert needle in doc, needle
    # Every command uses the one identity, no wider variant.
    identities = re.findall(r"--certificate-identity-regexp '([^']*)'", doc)
    assert identities, "no cosign verify identity in the doc"
    assert set(identities) == {COSIGN_IDENTITY_REGEXP}
    # The exact release identity is offered as well, and it is covered by the regexp.
    exact = re.findall(r"--certificate-identity (\S+)", doc)
    assert exact == [COSIGN_RELEASE_IDENTITY] * len(exact) and exact
    assert re.match(COSIGN_IDENTITY_REGEXP, COSIGN_RELEASE_IDENTITY)
    # On a multi-platform image the short form prints null; it must not be recommended.
    assert "--format '{{ json .SBOM.SPDX }}'" not in doc
    # The README only points here; it does not repeat the text.
    readme = _read("README.md")
    assert f"]({SUPPLY_CHAIN_DOC})" in readme
    assert "## Supply chain: SBOM and provenance" in readme
    assert readme.index("## License") < readme.index("## Supply chain: SBOM and provenance")


@pytest.mark.parametrize(
    ("page", "heading"),
    [
        ("website/src/content/docs/admin/security.md", "## Verify the image signature"),
        ("website/src/content/docs/de/admin/security.md", "## Die Image-Signatur prüfen"),
    ],
)
def test_website_explains_signature_verification(page: str, heading: str) -> None:
    """The canonical docs (EN and DE) carry the same verify command as docs/supply-chain.md."""
    text = _read(page)
    assert heading in text
    identities = re.findall(r"--certificate-identity-regexp '([^']*)'", text)
    assert identities == [COSIGN_IDENTITY_REGEXP]
    assert "--certificate-oidc-issuer https://token.actions.githubusercontent.com" in text
    digest = (
        "imagetools inspect ghcr.io/strausmann/labelyard:<version>"
        " --format '{{ .Manifest.Digest }}'"
    )
    assert digest in text
    assert "ghcr.io/strausmann/labelyard@<digest>" in text
