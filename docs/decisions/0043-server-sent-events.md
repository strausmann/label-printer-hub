<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0043 — Live updates reach the browser as one Server-Sent Events stream of JSON frames

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** maintainer
- **Decision labels:** none
- **Applies to:** `backend/app/api/routes/events_v1.py`, `backend/app/services/event_bus.py`, `backend/app/services/sse_snapshot.py`, `frontend/src/api/events.ts`, reverse-proxy documentation
- **Supersedes:** 0009
- **Related:** 0039 (job events), 0040 (status and tape events), 0047 (one process), 0048 (React UI), 0051 (`/api/v1`)

## Decision

1. Live updates (job and run states, printer status, tape and roll changes, sheet updates, printer list changes) travel **server to client over Server-Sent Events**. We use neither WebSockets nor polling for them.
2. There is **one stream**, `GET /api/v1/events`, optionally limited by `?printer_id=<uuid>` (an unknown printer answers `404`). Frames are `text/event-stream` with `id:`, `event: <type>` and a JSON `data:` object `{channel, printer_id, type, ts, data}`. The UI opens one `EventSource` per tab; the UI reads no HTML fragments from the stream.
3. The stream authenticates like every read route (API key header, session cookie, SSO) and subscribes only to printers the caller may see. An API key without admin scope gets the job and run events only for the jobs and runs it submitted.
4. On connect the stream sends `: connected`, a `hello` frame with the hub version, then a **snapshot per visible printer** (`id: 0`), then live events. Printers that appear or change later (`hub.printers_changed`) are picked up without reconnecting. A reconnect receives a fresh snapshot; the hub does not replay missed events.
5. A `: keepalive` comment goes out every `sse_heartbeat_s` (default 30 s). On the same beat the credentials are re-checked, and the stream ends with `event: auth.expired` once they are gone.
6. Events are distributed by an **in-memory `EventBus`** in the one backend process. Each subscriber has a bounded queue (`sse_queue_size`, default 32) that drops the oldest event when full; more than `sse_max_subscribers` (default 100) subscribers per printer answers `429`.
7. The response carries `Cache-Control: no-cache` and `X-Accel-Buffering: no`; operators' reverse proxies must not buffer the stream (documented for Caddy and Traefik).
8. The browser client reconnects with backoff (1 s up to 30 s).

## Context

The data flow is server to client only: the browser submits through plain HTTP and needs live state without reloading. The same stream had to survive the move from HTML fragments (HTMX) to a React app, which reads typed JSON.

## Rejected alternatives

- WebSockets: bidirectional capability goes unused; the upgrade complicates reverse proxies; ping/pong would be reinvented.
- Polling: at least the poll interval of latency, load grows with open tabs, fast transitions are missed.
- Long polling: more complex than SSE with the same result.
- `Last-Event-ID` replay: not built; a snapshot on connect gives the same end state with less state to keep.

## Consequences

- A proxy that buffers responses breaks live updates; the install documentation names the settings.
- The `EventBus` lives in one process; running several hub processes would need a shared bus (not planned, 0047).
- A slow subscriber loses old events, never blocks a publisher; the next snapshot or query corrects the view.

## Enforced by

- `backend/tests/integration/api/test_events_v1.py`: `test_stream_json_frames`, `test_stream_greets_with_the_version`, `test_snapshot_is_emitted_per_printer`, `test_revoked_session_gets_auth_expired`, `test_valid_session_gets_keepalive_not_auth_expired`, `test_subscriber_cap_429`, `test_restricted_key_stream_excludes_other_printers`
- `backend/tests/integration/api/test_events_job_ownership.py` (rule 3, job ownership)
- `backend/tests/unit/services/test_event_bus.py::test_drop_oldest_when_full`
- `frontend/src/api/events.test.ts` (client behaviour). Rule 7 (headers) is not enforced by a test.

## Revisit when

The UI needs to push messages to the server asynchronously (for example collaborative editing), or the hub is run as several processes.

## References

- Supersedes ADR 0009, which holds the history (original 2026-05-10 decision with HTMX and a Go proxy; the JSON stream replaced it with ADR 0015 and ADR 0016).
- Issue [#14](https://github.com/strausmann/labelyard/issues/14) (event bus), [#294](https://github.com/strausmann/labelyard/issues/294) (job ownership on the stream).
- [MDN: Server-sent events](https://developer.mozilla.org/docs/Web/API/Server-sent_events)
