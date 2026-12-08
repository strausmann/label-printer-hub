<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0067 — A USB-only P-touch reaches the hub through a network bridge that answers like a network printer

- **Status:** Accepted
- **Date:** 2026-12-08
- **Deciders:** Björn Strausmann
- **Decision labels:** D50
- **Applies to:** `examples/usb-bridge/` (`ptouch_bridge.py`, `ptouch-bridge.service`, README), the `PTD600Driver` in `backend/app/printer_models/pt.py`, the printers page and the install page "USB printers through a bridge"
- **Related:** 0036 (exposure of the bridge), 0038 (one driver per model), 0040 (status over SNMP), 0062 (confirmed prints)

## Decision

1. **The hub never opens a USB device.** A printer with USB only is plugged into a small Linux computer that runs the bridge; the hub sees a network printer at that address.
2. **The bridge speaks what the hub already reads.** Raw print data on TCP 9100 (bytes and status replies both ways, one client at a time) and SNMP v1/v2c Get, GetNext and GetBulk on UDP 161 with the objects the hub reads before and after every print: `hrPrinterStatus`, `hrPrinterDetectedErrorState`, `prtInputMediaName`, `prtMarkerLifeCount`, the Brother PJL id, serial number and MAC. The values come from the printer's own 32-byte status block (`ESC i S`) and the notifications it sends while printing.
3. **No hub status mode without SNMP.** Status discovery, tape detection, error bits and print confirmation through the label counter (0040, 0062) work unchanged. A printer that is switched off gets no SNMP answer, so the hub shows it offline.
4. **The bridge is generic for P-touch over USB.** It reads the model from the USB product name (`MDL:<name>`); a model still needs its driver in the hub (0038). The PT-D600 is the first, tested on hardware; it has no half cutter (0035).
5. **The bridge is an example, not part of the image.** It is Python 3.10+ with the standard library only, runs without root, and is installed by the operator. Its exposure is the operator's to isolate (0036).
6. **The label counter appears after the printer's first report** (`PTB_LABEL_COUNTER=auto`). A job before that is not confirmed by a count; the setup text tells the operator to make one print after installing the bridge.
7. **An open cover reads as an open cover.** The bridge infers "no tape" from width 0 or media type 0 only while the cover-open bit is not set, and the hub checks `doorOpen` before `noPaper`.

## Context

The PT-D600 has USB only. The hub's preflight and its confirmation of prints read SNMP, and a plain USB-to-TCP forwarder carries neither: the printer answers an empty USB read whenever it has nothing to say, which such a forwarder takes for the end of the connection.

## Rejected alternatives

- A plain forwarder (`p910nd`, `socat`) with a hub status mode without SNMP: needs a second status path in the hub and loses the counter.
- USB/IP: more transparent, but more moving parts (#375).

## Consequences

- A USB printer needs a second small computer; the hub stays free of USB code.
- The bridge is one more network service to isolate (0036).

## Enforced by

- `examples/usb-bridge/test_ptouch_bridge.py` (`python3 -m unittest discover -s examples/usb-bridge`): the SNMP answers, the page count, the cover and tape faults
- `backend/tests/unit/printer_models/test_pt_d600_driver.py`, `backend/tests/unit/test_usb_bridge_error_map.py`
- Not enforced: rules 1 and 5 (what the hub image does not contain).

## Revisit when

A second USB printer family (QL over USB, #375) needs the same bridge, or the hub gains a status path without SNMP.

## References

- https://github.com/strausmann/labelyard/issues/375
- https://github.com/strausmann/labelyard/pull/457
- https://github.com/strausmann/labelyard/issues/495
