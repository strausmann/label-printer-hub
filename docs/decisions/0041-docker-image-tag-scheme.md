<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0041 — One multi-architecture image `labelyard`, tagged by release stage

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** none
- **Applies to:** `.github/workflows/docker-publish.yml`, `.github/workflows/preview-image.yml`, `backend/Dockerfile` (OCI labels), the install examples in `examples/` and the website install pages
- **Supersedes:** 0007
- **Related:** 0047 (one image), 0058 (the name), 0031 (SBOM, provenance and signature of every tagged image), 0042 (the release that triggers the build), 0057 (preview images from milestone branches)

## Decision

1. **One image, `labelyard`**, published to `ghcr.io/strausmann/labelyard` and `docker.io/bstrausmann/labelyard`. The name is written out in the workflow, not derived from the repository name. Docker Hub receives exactly the tags GHCR receives (releases, previews, `dev`) whenever its secrets are set; only a manual branch build stays off it.
2. **A stable release** (`x.y.z` without a hyphen) publishes four tags on one digest: `x.y.z`, `x.y`, `x` and `latest`.
3. **A pre-release** (a hyphen in the version, such as the preview `x.y.z-rc.N` built from a milestone branch) publishes **only its full version tag** and never moves `x.y`, `x` or `latest`.
4. **A push to `main`** publishes the rolling tag `dev`. A manual build of another branch publishes the branch name (slashes replaced by `-`) to GHCR only.
5. **Every tag is a multi-architecture manifest** for `linux/amd64` and `linux/arm64`, assembled from per-platform digests built on native runners; the workflow fails when either architecture is missing from a tag.
6. **A release build checks out the release tag itself** and rejects a tag input that is not a semantic version.
7. **OCI labels** are set on every image, including `org.opencontainers.image.version`, `.revision`, `.source` and `.licenses`.
8. The install examples and the website install pages pin one plain release version, not older than the newest release minor.

## Context

Users want to pin at the granularity they trust: exact (`1.2.3`), a minor line, a major line, or "latest stable". Pre-releases and previews must never take over a floating tag, or downstream automation (Renovate, Watchtower) would adopt an unfinished version. Since the UI is served by the backend (0047), there is exactly one image to tag.

## Rejected alternatives

- Full version plus `latest` only: forces users to pin exactly or trust `latest`, with nothing between.
- Full version only, no `latest`: makes "give me something that works" harder and gives a poor first impression.

## Consequences

- All tags of a release point to one digest, so the extra tags cost no storage.
- A new major version overwrites `latest` and starts a new `x` line.
- `dev` is a moving development image built from `main`, not a release.
- Images published before the rename are not updated (0058).

## Enforced by

- `backend/tests/unit/test_release_workflows.py::test_prerelease_never_floats`, `::test_docker_hub_gets_every_flavor_but_branch`, `::test_image_ref_is_explicit`, `::test_release_builds_from_tag`, `::test_release_tag_regex_accepts_only_semver`
- The "Verify multi-arch manifest" step of `docker-publish.yml` (rule 5)
- `backend/tests/unit/test_documented_image_version.py` (rule 8)
- OCI labels (rule 7): not enforced by a test other than `test_oci_title_matches_dockerfile`.

## Revisit when

A second architecture or a second image (for example a slim variant) is published, or a registry other than GHCR and Docker Hub is added.

## References

- Supersedes ADR 0007, which holds the history (amendments by ADR 0015: single image; ADR 0026: image name `labelyard`).
- Workflow: [`.github/workflows/docker-publish.yml`](../../.github/workflows/docker-publish.yml).
- Related ADRs: [0031](0031-licence-and-supply-chain.md).
