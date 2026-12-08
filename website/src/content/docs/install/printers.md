---
title: Connecting printers
description: Which printers Labelyard drives, what the network has to allow, and how to add a printer in the web UI.
sidebar:
  label: Printers and hardware
---

Labelyard reaches every printer over the network. A P-touch with USB only reaches it through a small network bridge, see [USB printers through a bridge](#usb-printers-through-a-bridge). You add printers in the web UI under **Settings > Printers**, at runtime and without a restart; there are no printer variables.

## Tape printers

Brother PT-Series and QL-Series printers on the network, for example the PT-P750W and the QL-820NWB. The hub prints on TCP port 9100 and reads the printer's status, including the loaded tape or label roll, over SNMP (UDP port 161).

The Brother QL-1110NWB is the wide model of the same family. It takes the continuous DK rolls of the QL-820NWB (12, 29, 38, 50, 54 and 62 mm, so Grocy labels print on 62 mm) and the 102 mm roll. The hub drives it like the QL-820NWB, but nobody has printed on one with the hub yet, so the printer form marks it "not tested" ([#259](https://github.com/strausmann/labelyard/issues/259)). As on every QL model, die-cut rolls are refused. On 102 mm a label runs across the roll by default, with the same three arrangements as on 62 mm, drawn larger:

![A label on 102 mm tape, laid across the roll with the Compact arrangement: QR code on the left, asset tag, title and two detail lines beside it (rendered by the hub, not printed)](../../../assets/printers/ql102-across-compact.png)

You find a printer's address in your router's DHCP leases, on the printer's own display or web page, or with a scan of your network for the two ports:

```bash
nmap -p 9100,161 192.0.2.0/24 --open
```

Check from the host that runs the hub before you add the printer:

```bash
# printing
nc -zv <printer-address> 9100
# status; the answer names the maker and the model
snmpwalk -v 2c -c public <printer-address> 1.3.6.1.4.1.2435.2.3.9.1.1.7.0
```

If SNMP does not answer, open the printer's own web page and enable SNMPv1/v2c with the community `public` (on many models under **Network > Protocols > SNMP**).

### Models marked not tested

The printer form marks a model "not tested" when the hub drives it like a tested model of the same family, through the same printing library, but nobody has printed on one with the hub yet. It should work; it is not proven. Your first print is the test. Please report it, whether it works or not: for the QL-1110NWB in [#259](https://github.com/strausmann/labelyard/issues/259), for any other model with the [printer compatibility form](https://github.com/strausmann/labelyard/issues/new?template=printer-compatibility.yml). Name the model, the tape or roll, and what came out of the printer.

### Status discovery

The hub reads the state and the tape of a tape printer over SNMP only when **Status discovery** is on for that printer. In the printer form under **Settings > Printers**, switch it on and enter the **SNMP community** (`public` unless you changed it on the printer). The hub stores the community and never shows it again: the field stays empty, and a note says that one is stored. Leave the field empty to keep it, or type a new one to replace it. If you change the host or the port, enter the community again; the hub does not send a stored community to another address. Printing works without discovery; the overview then shows the printer as not monitored.

## USB printers through a bridge

A P-touch that has USB only, such as the PT-D600, is plugged into a small Linux computer next to it, for example a Raspberry Pi. The bridge on it offers the printer on TCP port 9100 and answers the hub's SNMP questions with the printer's own status, so the hub treats it like a network printer, status discovery and the label counter included. The bridge is a single Python script without dependencies, in [`examples/usb-bridge/`](https://github.com/strausmann/labelyard/tree/main/examples/usb-bridge) of the repository. Tested by a contributor with the PT-D600; other P-touch models with USB will likely work. Tested one? Please tell us with a [printer compatibility report](https://github.com/strausmann/labelyard/issues/new?template=printer-compatibility.yml).

:::caution[The bridge has no login]
Anyone who can reach TCP port 9100 can send raw data to the printer, and anyone who can reach UDP port 161 gets SNMP answers that can be larger than the request, so the bridge can be abused to amplify traffic towards a third host. Run it only on a network that the hub and the bridge share alone: a dedicated Docker network, a VLAN, or a firewall rule that admits only the hub. Set `PTB_BIND` to the bridge's address on that network.
:::

The computer needs Linux with Python 3.10 or later; Raspberry Pi OS has both, and its kernel module `usblp` makes the printer `/dev/usb/lp0`.

1. Plug the printer in, switch it on and check that it is there:

   ```bash
   ls -l /dev/usb/lp0
   ```

2. Copy `ptouch_bridge.py` and `ptouch-bridge.service` onto the computer and start the bridge. It runs without root: the printer belongs to the group `lp`, and the service only gets the right to use port 161.

   ```bash
   sudo install -m 755 ptouch_bridge.py /usr/local/bin/ptouch-bridge
   sudo install -m 644 ptouch-bridge.service /etc/systemd/system/
   sudo systemctl daemon-reload && sudo systemctl enable --now ptouch-bridge
   ```

3. Add the printer under **Settings > Printers** like a network printer: the computer's address as the host, port `9100`, model `PT-D600`, **Status discovery** on with the community `public`. The checks above work the same way; the SNMP answer names the model the bridge found on USB.
4. Make a test print right after you install the bridge. With `PTB_LABEL_COUNTER=auto` (the default in the service file) the bridge offers the label counter only after the printer has reported its first label. A job before that makes the hub log that the printer refused the counter, and for the next hour jobs count as printed without confirmation.

The bridge's settings are in the service file: `PTB_DEVICE` (the printer device), `PTB_BIND` (the address the bridge listens on, `0.0.0.0` by default: all interfaces), `PTB_COMMUNITY` (the SNMP community), `PTB_NET_IF` (the network interface whose address the bridge reports), `PTB_MAX_CONNECTIONS` (connections served at once, 4 by default), `PTB_JOB_DEADLINE_S` (the longest a print job may take, 120 seconds by default), `PTB_FIRST_BYTE_TIMEOUT_S` (how long a new connection may stay silent, 10 seconds by default) and `PTB_LABEL_COUNTER`. The label counter counts the labels the printer reports as printed. With `auto` the bridge offers it once the printer has reported its first label, so the test print counts as printed and every later job is confirmed by the counter; `on` offers it at once, `off` never. `journalctl -u ptouch-bridge -f` shows every job with its pages and what the printer reports.

Good to know:

- The bridge has no sign-in, see the warning above. A client that holds the connection without sending data is dropped, and at most 4 connections are served at once.
- The PT-D600 has a full cutter only. The hub cuts its labels fully, also when a half cut is asked for.
- The PT-D600 does not notice when a tape cassette runs out: labels printed on an empty cassette count as printed.
- One print job at a time. The hub's queue sends one job after the other anyway.

## Page printers

Office printers that speak IPP print label sheets. Add them as **Page printer (IPP)** with their IPP address, for example `ipp://printer.example.invalid:631/ipp/print`. Read the printer once before saving, so the hub knows its trays; then enable the trays you use and choose a default. See [sheets and layouts](/using/sheets/) for what happens next.

## After adding a printer

- **Test print.** Each printer has a test print, so you see at once that the address and the protocol work. The test label shows the printer's name, the tape width, the date and a 50 mm ruler on every tape the printer takes; from 29 mm it also carries a QR code to the printer's page.
- **Calibrate page printers.** A page printer rarely prints exactly where the page says. Print the calibration page, measure how far it is off, and the hub moves every print on that tray by the opposite. [Calibrate a page printer](/using/calibration/) walks you through it.
- **Watch the status.** The printer's page shows its state live: ready, printing, cover open, out of material.

The container needs to reach the printer's network. With the default bridge network that works as long as the host can reach it; if not, check routing and firewalls between the Docker host and the printers.
