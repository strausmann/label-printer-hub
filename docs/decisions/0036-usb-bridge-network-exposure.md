<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0036 — The USB bridge is an unauthenticated service; the operator isolates it

- **Status:** Accepted
- **Date:** 2026-12-02
- **Deciders:** maintainer

## Context

The Brother PT-D600 has USB only. The bridge in `examples/usb-bridge/` ([#457](https://github.com/strausmann/labelyard/pull/457), refs [#375](https://github.com/strausmann/labelyard/issues/375)) makes it look like a network printer: it offers raw printing on TCP 9100 and a small SNMP agent on UDP 161, so the hub can drive and monitor it like any other tape printer. That makes the bridge a network service with no login, running on a small computer next to the printer.

The review of the pull request found problems of two kinds:

- **It broke the bridge or the printer:** a crash on a UDP reply that could not be sent (a spoofed broadcast source), an unbounded thread per connection, a client that could hold the printer for as long as it kept the connection open, a blocking write to the printer that wedged the bridge for good when the printer stopped taking data, and a systemd `DeviceAllow=` that named a group that does not exist (`char-usblp`; `/proc/devices` calls major 180 `usb`), so the closed device policy blocked the printer.
- **It was open by design:** anyone who reaches port 9100 sends raw bytes to the printer, and anyone who reaches port 161 gets SNMP answers. A GetBulk with many variable bindings is answered with roughly 38 to 50 times the size of the request, so with a spoofed source address the agent can amplify traffic towards a third host. The default bind is `0.0.0.0` (CodeQL alert 66, dismissed with the reason below).

## Decision

We fix what breaks the bridge or the printer, and we leave the exposure of the network service with the operator, who is told about it plainly. We do not cap the size of the SNMP responses.

The fixes: the SNMP reply that cannot be sent is logged once and the agent keeps serving; at most `PTB_MAX_CONNECTIONS` (4) raw connections are served at once; a job has a total deadline (`PTB_JOB_DEADLINE_S`, 120 s) and the first byte a short one (`PTB_FIRST_BYTE_TIMEOUT_S`, 10 s); the printer device is opened non-blocking and a write waits with `select()` only until that deadline; a client that does not read the printer's answers is dropped instead of stalling the status reader; the unit allows `char-usb` and is hardened.

The exposure is documented and pointed out, not engineered away: a warning box on the printers page (English and German), the same warning as the first item of "Who can print" in the bridge README, a note on the 1.8.0 upgrade page, and one `WARNING` line in the startup log whenever the bridge binds `0.0.0.0`. The warning says to run the bridge only on a network that the hub and the bridge share alone (a dedicated Docker network, a VLAN or a firewall rule that admits only the hub) and to set `PTB_BIND` to that address. The default bind stays `0.0.0.0` because the hub runs on another host and the bridge cannot know which of its addresses the hub reaches; CodeQL alert 66 is dismissed with that reason.

This is a decision for this one example and not a rule for other services: a component that the hub ships and supports does not get to leave an open amplifier to its operator.

## Options considered

### Option A — fix what breaks, document the exposure, leave the SNMP responses uncapped (picked)
- Pros: the bridge stays one small file; the fixes protect the printer and the bridge itself; network isolation, which the operator needs anyway for port 9100, removes the amplification as well; the warning is hard to miss (page, README, upgrade note, log).
- Cons: an operator who ignores the warning runs an amplifier and an open print port.

### Option B — cap the SNMP responses (1472 bytes, `tooBig` for what does not fit, a limit on variable bindings)
- Pros: removes the amplification at the source.
- Cons: more code and tests in an example for a threat that isolating the network removes; it would still leave port 9100 open. Rejected.

### Option C — require `PTB_BIND` (no default address)
- Pros: nobody listens on all interfaces by accident.
- Cons: the bridge must work out of the box; a missing setting would be the first thing a new user meets. Rejected; the startup warning covers the default.

## Consequences

- Operators of the bridge isolate it themselves: a Docker network, a VLAN or a firewall rule, and `PTB_BIND`.
- The bridge README, the printers page and the upgrade page carry the warning; a change to one is made in all of them.
- Revisit this decision if the bridge stops being an example and becomes a supported component of the hub: then the SNMP responses are capped and the bind address is required.
- The bridge's tests run in CI (`bridge` job), so a change to these limits is checked.

## References

- Pull request: [#457](https://github.com/strausmann/labelyard/pull/457); issue [#375](https://github.com/strausmann/labelyard/issues/375)
- [`examples/usb-bridge/README.md`](../../examples/usb-bridge/README.md), "Who can print"
- Related: [0004](0004-plugin-architecture-for-printer-models.md) (printer models are drivers)
