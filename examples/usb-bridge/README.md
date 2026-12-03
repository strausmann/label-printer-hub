<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# USB network bridge

Makes a USB-only P-touch (tested: PT-D600) look like a network printer to Labelyard: raw printing on
TCP 9100 and the printer's status over SNMP (UDP 161), from a small Linux computer the printer is
plugged into. Setup, settings and limits: <https://labelyard.app/install/printers/#usb-printers-through-a-bridge>.

| File | What it is |
|---|---|
| `ptouch_bridge.py` | The bridge, Python 3.10+, standard library only. Install as `/usr/local/bin/ptouch-bridge` |
| `ptouch-bridge.service` | The systemd unit: no root, settings as `PTB_*` environment variables |
| `test_ptouch_bridge.py` | Its tests: `python3 -m unittest discover -s examples/usb-bridge` |

## What the hub reads

| SNMP object | OID | From the printer's status |
|---|---|---|
| `hrPrinterStatus` | `1.3.6.1.2.1.25.3.5.1.1.1` | `3` idle, `4` printing (pages sent and not yet reported printed) |
| `hrPrinterDetectedErrorState` | `1.3.6.1.2.1.25.3.5.1.2.1` | no tape, cover open, cutter jam, other faults (RFC 3805 bits) |
| `prtInputMediaName` | `1.3.6.1.2.1.43.8.2.1.12.1.1` | loaded tape, for example `12mm(0.47")` |
| `prtMarkerLifeCount` | `1.3.6.1.2.1.43.10.2.1.4.1.1` | labels the printer reported as printed (`PTB_LABEL_COUNTER`) |
| Brother PJL id | `1.3.6.1.4.1.2435.2.3.9.1.1.7.0` | `MFG:Brother;CMD:PT-CBP;MDL:<USB product name>;CLS:PRINTER;` |
| `prtGeneralSerialNumber`, `ifPhysAddress` | `…43.5.1.1.17.1`, `…2.2.1.6.1` | the printer's USB serial number, the bridge's network address |

The bridge answers a status question with the printer's reply to `ESC i S`; while a job prints it
does not ask the printer and uses the notifications the printer sends by itself. When the printer
is off or unplugged, it does not answer, so the hub shows the printer as offline.

## Who can print

> **The bridge has no login.** Anyone who can reach TCP port 9100 can send raw data to the printer,
> and anyone who can reach UDP port 161 gets SNMP answers that can be larger than the request, so
> the bridge can be abused to amplify traffic towards a third host. Run it only on a network that the
> hub and the bridge share alone: a dedicated Docker network, a VLAN, or a firewall rule that admits
> only the hub. Set `PTB_BIND` to the bridge's address on that network. This is a decision for this
> example, not a general rule ([ADR 0036](../../docs/decisions/0036-usb-bridge-network-exposure.md)).

Port 9100 takes any bytes the printer understands: print jobs, but also any other command. Port 161
gives away the printer's model, serial number, the bridge's MAC address and the label counter to
anyone who knows the SNMP community (`public` unless `PTB_COMMUNITY` is changed).

- The bridge listens on all addresses (`PTB_BIND=0.0.0.0`) so that the hub, which runs on another
  computer, reaches it without further setup. On a computer with more than one network, set
  `PTB_BIND` to the address of the interface the hub uses, for example the one on the printer
  network, or none of the others get an answer.
- Let only the hub's host reach ports 9100 and 161, for example with a firewall on the bridge:

  ```bash
  sudo nft add rule inet filter input ip saddr != 192.0.2.20 tcp dport 9100 drop
  sudo nft add rule inet filter input ip saddr != 192.0.2.20 udp dport 161 drop
  ```

  (`192.0.2.20` stands for the hub's address; the table and chain names depend on your setup.)
- A client cannot hold the printer: a job must finish within `PTB_JOB_DEADLINE_S` (default 120 s) and
  its first byte must arrive within `PTB_FIRST_BYTE_TIMEOUT_S` (default 10 s). At most
  `PTB_MAX_CONNECTIONS` (default 4) connections are served at once; further ones are closed.
  Raise the deadline if a very large batch needs longer.
- The single SNMP thread waits up to 1.5 s for the printer's status reply, so a flood of SNMP
  requests delays the hub's own status polls: another reason to isolate the bridge.

## After installing the unit

The unit closes the device policy and allows only the USB character devices. After
`systemctl enable --now`, check that the printer is really allowed, and print once:

```bash
systemctl show -p DeviceAllow ptouch-bridge     # must list: char-usb rw
journalctl -u ptouch-bridge -n 20               # "printer connected", not "printer not available"
```

A "Permission denied" for the printer device in the journal means the device policy blocks it.
