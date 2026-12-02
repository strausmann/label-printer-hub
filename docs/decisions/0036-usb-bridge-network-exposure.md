<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0036 — The USB bridge is an unauthenticated service; the operator isolates it

<!-- One decision per ADR, one screen (about 60 lines). Only what is needed to evaluate and apply the decision. Derivations, measurements and discussion live in the issue or PR and are linked under References. Written by the project owner only. -->

- **Status:** Accepted
- **Date:** 2026-12-02
- **Deciders:** maintainer
- **Decision labels:** D40
- **Applies to:** `examples/usb-bridge/*`, `examples/usb-bridge/ptouch-bridge.service`, the printers page and the 1.8.0 upgrade page (en, de)
- **Related:** 0004

## Decision

1. The bridge in `examples/usb-bridge/` has no login: TCP 9100 takes raw bytes for the printer, UDP 161 answers SNMP to anyone. The operator isolates it (a dedicated Docker network, a VLAN, or a firewall rule that admits only the hub) and sets `PTB_BIND` to its address there.
2. What breaks the bridge or the printer is fixed in the bridge: a reply that cannot be sent does not end the agent, at most `PTB_MAX_CONNECTIONS` (4) connections are served, a job has a total deadline (`PTB_JOB_DEADLINE_S`, 120 s) and the first byte a short one (`PTB_FIRST_BYTE_TIMEOUT_S`, 10 s), device writes are non-blocking and bounded by that deadline, a client that does not read is dropped within `SINK_SEND_TIMEOUT_S`, and the unit allows `char-usb`.
3. The size of SNMP responses is **not** capped. This is a decision for this one example, not a rule for other services.
4. The default bind stays `0.0.0.0`, because the hub runs on another host. The bridge logs one `WARNING` at startup when it binds `0.0.0.0`.
5. The exposure is pointed out in four places: the caution box on the printers page (en, de), the first item of "Who can print" in the bridge README, the 1.8.0 upgrade page, and the startup log.

## Context

The PT-D600 has USB only, so the bridge makes it look like a network printer to the hub. That makes it a small unauthenticated network service on the user's computer. The review of #457 found faults that broke the bridge and the printer, and an SNMP agent that answers a spoofed GetBulk with up to about 50 times the request.

## Rejected alternatives

- Cap SNMP responses (1472 bytes, `tooBig`): more code and tests in an example for a threat that network isolation removes, and port 9100 stays open anyway.
- Require `PTB_BIND` (no default address): the bridge must work out of the box; the startup warning covers the default.

## Consequences

- Operators of the bridge isolate it themselves; an operator who ignores the warning runs an open print port and an SNMP amplifier.
- The warning is kept in step in all four places; a change to one is made in all of them.
- CodeQL alert 66 (bind to all interfaces) is dismissed with the reason in rule 4.

## Enforced by

`examples/usb-bridge/test_ptouch_bridge.py` (CI job `usb-bridge`): the startup warning, the connection limit, the job and first-byte deadlines, the bounded device write and sink send, the unit's `DeviceAllow`. The documentation rule (rule 5) is not enforced.

## Revisit when

The bridge stops being an example and becomes a supported component of the hub: then SNMP responses are capped and the bind address is required.

## References

- [#457](https://github.com/strausmann/labelyard/pull/457) (refs [#375](https://github.com/strausmann/labelyard/issues/375))
- CodeQL alert 66
