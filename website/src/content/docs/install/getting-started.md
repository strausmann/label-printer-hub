---
title: Getting started
description: "From nothing to a printed label: start the hub, sign in, add a printer, print, install the web app on a phone and connect webhooks."
---

This page takes you from nothing to a printed label: start the hub, sign in, add a printer, print, install the web app on a phone, and connect Spoolman or Grocy.

## 1. Start the hub

The hub is one container. Pick the compose file in [`examples/`](https://github.com/strausmann/labelyard/tree/main/examples) that matches your setup (standalone, Traefik, Pangolin, Caddy; [Docker Compose](/install/) and [reverse proxy](/install/reverse-proxy/) explain the variants) and copy it together with `.env.example`.

```bash
git clone https://github.com/strausmann/labelyard.git
cd labelyard/examples
cp .env.example .env
```

Set at least these two values in `.env`:

| Variable | Value |
|---|---|
| `LABELYARD_SECRET_KEY` | encrypts the secrets stored in the database; generate with `openssl rand -base64 32 \| tr '+/' '-_'` |
| `LABELYARD_PUBLIC_URL` | the address you open the hub at, for example `http://localhost:8000` or `https://labelyard.example.com` |

Keep the secret key: without it the stored secrets cannot be decrypted.

```bash
docker compose -f compose.standalone.yml up -d
until curl -fsS http://localhost:8000/healthz; do sleep 2; done
curl http://localhost:8000/api/v1/info
```

The first start takes up to about 30 seconds; the loop waits until the hub answers, then both calls answer with `200`. To test a release candidate, set `HUB_VERSION` in `.env` to its full tag first, for example `1.8.0-rc.2` ([testing a release candidate](/install/#testing-a-release-candidate)). To try the hub without any printer or reverse proxy, `docker compose -f ../dev/docker-compose.smoke.yml up --build` (from `examples/`) builds it from the local tree.

### Sign in

A fresh install has no API key. Create the first admin key inside the container:

```bash
docker exec labelyard labelyard admin create-key --scope admin --name first-admin
```

Open the hub in a browser and sign in with that key. (Alternative: set `LABELYARD_BOOTSTRAP_ADMIN_KEY` to a one-time key of 32 or more characters and use it for the first sign-in.) Until a usable admin key exists, the sign-in page shows this command too. For that, the public `GET /api/v1/info` answers `auth.first_run`, a single true or false that tells anyone who can reach the hub whether a usable admin key exists (it turns true again when the last one is disabled or expired); it grants nothing, and creating a key needs shell access to the hub. Further keys, with the scopes `read`, `print` or `admin` and, under **Printers**, an optional restriction to chosen printers, are made under **Settings > Access and keys**. After the first sign-in the overview shows **Set up this hub** with the next steps until a printer exists.

## 2. Add your first printer

Printers are not configured in `.env`. Open **Settings > Printers** and add one:

| Field | Meaning |
|---|---|
| Name | what people see |
| Slug | a short lower-case name for addresses and the API (3 to 64 letters, digits and dashes); it cannot be changed later |
| Driver | *P-touch (PT)* for a PT-Series tape printer, *Brother QL* for a QL-Series printer, *Page printer (IPP)* for a printer of sheets of labels (it takes the printer's address and is read once before saving) |
| Model | tape printers only, required; the form offers the model of the chosen driver |
| Host and Port | tape printers only: the printer's address and TCP port `9100`, for example `192.0.2.20` |
| IPP address | page printers only: the printer's IPP address, for example `ipp://printer.example.invalid:631/ipp/print`; **Read printer** reads it once before saving |
| Verify the printer certificate | page printers only, for an `ipps://` or `https://` address; leave it on unless the printer has no valid certificate |
| Trays | page printers only, after **Read printer**: turn off the trays you do not use and choose the default tray |
| Status discovery and SNMP community | tape printers only: reads the printer's state and tape over SNMP, see [Turn on status discovery](#turn-on-status-discovery) |
| Queue timeout (seconds) | how long the queue waits for the printer, 1 to 600 |
| Half cut by default | PT printers only, off for a new printer: a half cut cuts the tape but leaves the backing, so the labels of a print stay on one strip. It is the default of every print with several labels on this printer; a single label is always cut fully. A request can override it per print through the API (`options.half_cut`, or `half_cut_override` for a batch); the web interface cannot yet. A printer without a half cutter never half-cuts |

A page printer appears on the overview with its state and supplies, read over IPP. A tape printer added with status discovery off shows **Not monitored** and **Tape not known**: the hub does not read its status until status discovery is on, see [Turn on status discovery](#turn-on-status-discovery). Once it is on and the printer still shows as offline, check that the hub's container can reach the printer's address on the port.

### Turn on status discovery

The hub reads a tape printer's status and tape over SNMP, but only when status discovery is on for that printer. Printing does not depend on it: a print or a test print checks the printer once when it is sent. What stays unknown without it is the state and the tape shown on the overview.

In the printer form under **Settings > Printers**, switch on **Status discovery** and enter the **SNMP community**: `public` unless you changed it on the printer, at most 64 characters. The hub stores the community and never shows it again. It re-wires the printer when you save; the overview shows its state after the first reading, within about 30 seconds. If it then shows **Offline** with "No answer over SNMP", check that SNMP is on in the printer and that the community matches; [connecting printers](/install/printers/#status-discovery) has the commands to test it from the Docker host.

A tape printer cannot report the tape colour over the network. When the roll changes, the hub asks you once which colour is loaded.

## 3. Print your first label

In the web UI, open the print dialog for an item (search for an item of Snipe-IT, Grocy or Spoolman, or scan a code), choose the printer, the layout and the number of copies, check the preview and press **Print**. The job appears under **Jobs** and changes state as the queue works through it.

The same from a script, with an API key of scope `print`:

```bash
curl -X POST http://localhost:8000/api/v1/print \
  -H "X-Label-Hub-Key: $LABELYARD_KEY" \
  -H "Content-Type: application/json" \
  -d '{
        "content_type": "qr_two_lines",
        "data": {"title": "Asset 123", "primary_id": "ASSET-123",
                 "qr_payload": "https://assets.example.com/hardware/123"},
        "options": {"copies": 1}
      }'
```

The answer is `202` with a `job_id`; `GET /api/v1/jobs/<job_id>` shows the state. Instead of `data` you can send `"lookup": {"app": "snipeit", "identifier": "123"}` and the hub fetches the label content from the app. The full request body and the error codes are in the [API reference](/developers/api/); the interactive reference is `/docs` on a running hub.

To connect Snipe-IT, Grocy or Spoolman for lookups, open **Settings > Integrations** and enter the address and the key of the app. Changes apply on the next request, without a restart.

## 4. Install the web app on a phone

The hub is a progressive web app: it can be added to the home screen and opens like an app, and the camera can scan barcodes.

Browsers allow installing and camera access only on a secure origin: serve the hub over `https://` (the reverse-proxy examples do) or open it on `localhost`.

- **Android (Chrome):** open the hub, menu > *Install app* (or *Add to Home screen*).
- **iPhone and iPad (Safari):** open the hub, Share > *Add to Home Screen*.
- **Desktop (Chrome, Edge):** the install icon in the address bar.

The app has a **Scan** shortcut on the home-screen icon. Set `LABELYARD_PUBLIC_URL` to the address people open; with an `https` value the session cookies are `Secure`, so a browser will not send them to a plain-`http` name of the same hub.

On the phone, **Menu** at the top left opens every area: calibration, settings and the integrations. The magnifier at the top opens the search.

Pull down at the top of a page to reload it, in the browser and in the installed app; or use **Menu > Reload**.

In the installed app the hub keeps the gesture out of the way: it does nothing below the top of a page, inside a list that scrolls, behind an open dialog, in a text field or while a change is still being saved. In a browser tab the browser's own pull to refresh applies instead, and these safeguards do not: pulling down there can reload the page while a change is still being saved. **Menu > Reload** waits for the save to finish.

## 5. Webhooks: print when something happens

The hub accepts events from Spoolman and Grocy and prints the label of the item the event names.

| Method and path | Payload fields |
|---|---|
| `POST /api/v1/webhook/spoolman` | `spool_id` (string), `type` (string), optional `quantity` |
| `POST /api/v1/webhook/grocy` | `product_id` (string), `type` (string), optional `quantity` |

Unknown extra fields are ignored; a missing or mistyped required field answers `422`.

1. Open **Settings > Access and keys**, press **Generate a key** next to **Webhook key** and save it. No restart is needed. (Or set a key of at least 32 characters, for example from `openssl rand -hex 32`, as `LABELYARD_WEBHOOK_API_KEY` in the hub's `.env` and restart; a value set there wins and locks the field. A value that starts with `CHANGE_ME` is refused.)
2. Send it as the `X-API-Key` header with every call. Without a configured key the webhooks answer `503`; with a wrong key `401`.
3. More than `LABELYARD_WEBHOOK_LIMIT_PER_MINUTE` calls per minute (default 120, both routes together) answer `429` with `Retry-After`.

```bash
curl -X POST http://localhost:8000/api/v1/webhook/spoolman \
  -H "X-API-Key: $LABELYARD_WEBHOOK_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"spool_id": "42", "type": "updated"}'
```

What happens on a valid call:

- The hub prints **one** QR label on the **first enabled tape printer** (a page printer is never used for webhooks). A `quantity` in range prints as its third line (`qr_three_lines`), without one the label has two lines (`qr_two_lines`); it never changes the number of labels ([the quantity on the label](/integrations/webhooks/#the-quantity-on-the-label)).
- The label content comes from the integration (Spoolman or Grocy), so that integration must be configured; otherwise the call answers `503` with `integration_not_configured`. An unknown spool or product answers `404` with `app-lookup-not-found`.
- Printer problems (no tape, printer offline or disabled) answer like `POST /api/v1/print`: `409`, `422`, `502` or `503`. Nothing is queued in these cases.
- On success the answer is `202` with the job id. The webhook key cannot read the job; an admin or a single-sign-on user sees it under **Jobs**.

Behind Pangolin, give the webhook path `/api/v1/webhook/` its own resource that bypasses single sign-on, since the sender cannot log in; the key protects it ([`examples/compose.pangolin.yml`](https://github.com/strausmann/labelyard/blob/main/examples/compose.pangolin.yml), and [reverse proxy](/install/reverse-proxy/#pangolin)).

## Where to go next

- [Architecture](/developers/architecture/) and the [decisions](https://github.com/strausmann/labelyard/tree/main/docs/decisions) behind it
- [Plugin authoring](/developers/plugin-authoring/): add a printer model or a lookup plugin
- [Reverse proxy](/install/reverse-proxy/) for the proxy variants, [integrations](/integrations/#calling-labelyard-from-another-container) for using the hub from other containers
- [Troubleshooting](/admin/troubleshooting/) for the usual first-run problems
