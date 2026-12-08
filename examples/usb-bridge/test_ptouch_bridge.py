# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the USB network bridge, standard library only.

Run from the repository root: ``python3 -m unittest discover -s examples/usb-bridge``
"""

from __future__ import annotations

import contextlib
import errno
import importlib
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any, ClassVar

_STATE = tempfile.TemporaryDirectory()
os.environ["STATE_DIRECTORY"] = _STATE.name
sys.path.insert(0, str(Path(__file__).resolve().parent))
ptb: Any = importlib.import_module("ptouch_bridge")

HR_STATUS, HR_ERRORS = ptb.HR_PRINTER_STATUS, ptb.HR_PRINTER_ERROR_STATE
MEDIA, COUNTER = ptb.PRT_INPUT_MEDIA_NAME, ptb.PRT_MARKER_LIFE_COUNT


def status_block(
    *,
    err1: int = 0,
    err2: int = 0,
    width: int = 24,
    media: int = 0x01,
    kind: int = 0,
    phase: int = 0,
) -> bytes:
    """A 32-byte status block as a PT printer sends it."""
    b = bytearray(32)
    b[0:3] = b"\x80\x20\x42"
    b[3], b[4], b[5] = 0x30, 0x6A, 0x30
    b[8], b[9], b[10], b[11] = err1, err2, width, media
    b[18], b[19] = kind, phase
    return bytes(b)


class FakePrinter:
    """Stands in for ``Printer`` behind the SNMP agent."""

    def __init__(self, status: bytes | None, *, printing: bool = False, counter: bool = True):
        self.product, self.serial, self.count = "PT-D600", "D5G123456", 7
        self._status, self._printing, self._counter = status, printing, counter

    @property
    def counter_offered(self) -> bool:
        return self._counter

    def current_status(self) -> tuple[bytes | None, bool]:
        return self._status, self._printing


def request(
    oids: list[tuple[int, ...]], *, pdu: int = 0xA0, version: int = 1, community: bytes = b"public"
) -> bytes:
    vbl = b"".join(ptb.tlv(0x30, ptb.enc_oid(o) + b"\x05\x00") for o in oids)
    body = ptb.enc_int(4242) + ptb.enc_int(0) + ptb.enc_int(0) + ptb.tlv(0x30, vbl)
    return ptb.tlv(0x30, ptb.enc_int(version) + ptb.enc_str(community) + ptb.tlv(pdu, body))


def response(packet: bytes) -> tuple[int, int, list[tuple[tuple[int, ...], int, bytes]]]:
    """(request id, error status, [(oid, tag, value)]) of a GetResponse."""
    _, msg, _ = ptb.dec(packet, 0)
    _, _, p = ptb.dec(msg, 0)
    _, _, p = ptb.dec(msg, p)
    tag, pdu, _ = ptb.dec(msg, p)
    assert tag == 0xA2
    _, rid, q = ptb.dec(pdu, 0)
    _, err, q = ptb.dec(pdu, q)
    _, _, q = ptb.dec(pdu, q)
    _, vbl, _ = ptb.dec(pdu, q)
    out, pos = [], 0
    while pos < len(vbl):
        _, vb, pos = ptb.dec(vbl, pos)
        _, oid, r = ptb.dec(vb, 0)
        vtag, value, _ = ptb.dec(vb, r)
        out.append((ptb.dec_oid(oid), vtag, value))
    return int.from_bytes(rid, "big"), int.from_bytes(err, "big"), out


class BerTest(unittest.TestCase):
    def test_integers_round_trip(self) -> None:
        for v in (0, 1, 127, 128, 255, 256, -1, -128, -129, 2**31 - 1):
            _, body, _ = ptb.dec(ptb.enc_int(v), 0)
            self.assertEqual(int.from_bytes(body, "big", signed=True), v)

    def test_unsigned_keeps_the_high_bit_positive(self) -> None:
        _, body, _ = ptb.dec(ptb.enc_uint(0xFFFFFFFF, 0x41), 0)
        self.assertEqual(body, b"\x00\xff\xff\xff\xff")

    def test_oids_round_trip(self) -> None:
        for oid in (ptb.BROTHER_PJL, ptb.SYS_DESCR, (1, 3, 6, 1, 4, 1, 2435, 128, 16384)):
            _, body, _ = ptb.dec(ptb.enc_oid(oid), 0)
            self.assertEqual(ptb.dec_oid(body), oid)

    def test_long_lengths(self) -> None:
        blob = b"x" * 300
        tag, value, end = ptb.dec(ptb.tlv(0x04, blob), 0)
        self.assertEqual((tag, value, end), (0x04, blob, 304))

    def test_truncated_input_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            ptb.dec(b"\x04\x05abc", 0)


class StatusMappingTest(unittest.TestCase):
    def test_ready_printer_has_no_error_bits(self) -> None:
        self.assertEqual(ptb.error_bits(status_block()), b"\x00\x00")

    def test_cover_open_reports_only_the_cover(self) -> None:
        # With the cover open the PT-D600 reports width 0 / media 0x00 as well (tester report,
        # #495). That is no missing tape: only doorOpen, so the hub says "cover open".
        self.assertEqual(ptb.error_bits(status_block(err2=0x10, width=0, media=0)), b"\x08\x00")

    def test_no_cassette_with_the_cover_closed_is_no_paper(self) -> None:
        # The D600 sets no error bit then, so the width / media reading is the only hint.
        self.assertEqual(ptb.error_bits(status_block(width=0, media=0)), b"\x40\x00")

    def test_end_of_tape_stays_no_paper_with_the_cover_open(self) -> None:
        # An explicit end-of-media bit is a real report, not an inference from width / media.
        self.assertEqual(ptb.error_bits(status_block(err1=0x02, err2=0x10)), b"\x48\x00")

    def test_end_of_tape_and_cutter_jam(self) -> None:
        self.assertEqual(ptb.error_bits(status_block(err1=0x02)), b"\x40\x00")
        self.assertEqual(ptb.error_bits(status_block(err1=0x04)), b"\x04\x00")

    def test_the_faults_of_the_status_block_all_request_service(self) -> None:
        # (error info 1, error info 2): adapter, fan, turned off | system, cannot be fed,
        # overheating, communication, expansion buffer. The hub refuses a job on serviceRequested.
        for err1, err2 in [
            (0x40, 0),
            (0x80, 0),
            (0x20, 0),
            (0, 0x80),
            (0, 0x40),
            (0, 0x20),
            (0, 0x04),
            (0, 0x02),
        ]:
            with self.subTest(err1=err1, err2=err2):
                self.assertEqual(ptb.error_bits(status_block(err1=err1, err2=err2)), b"\x01\x00")

    def test_weak_batteries_is_a_warning_only(self) -> None:
        self.assertEqual(ptb.error_bits(status_block(err1=0x08)), b"\x80\x00")

    def test_incompatible_tape(self) -> None:
        self.assertEqual(ptb.error_bits(status_block(media=0xFF))[1], 0x20)

    def test_media_name(self) -> None:
        self.assertEqual(ptb.media_name(status_block(width=24)), '24mm(0.94")')
        self.assertEqual(ptb.media_name(status_block(width=12)), '12mm(0.47")')
        self.assertEqual(ptb.media_name(status_block(width=0, media=0)), "")


class SnmpTest(unittest.TestCase):
    preflight: ClassVar[list[tuple[int, ...]]] = [HR_STATUS, HR_ERRORS, MEDIA, COUNTER]

    def test_preflight_read(self) -> None:
        reply = ptb.handle_snmp(request(self.preflight), FakePrinter(status_block(width=12)))
        rid, err, binds = response(reply)
        self.assertEqual((rid, err), (4242, 0))
        self.assertEqual(binds[0], (HR_STATUS, 0x02, b"\x03"))  # idle
        self.assertEqual(binds[1], (HR_ERRORS, 0x04, b"\x00\x00"))
        self.assertEqual(binds[2], (MEDIA, 0x04, b'12mm(0.47")'))
        self.assertEqual(binds[3], (COUNTER, 0x41, b"\x07"))

    def test_printing(self) -> None:
        reply = ptb.handle_snmp(request([HR_STATUS]), FakePrinter(status_block(), printing=True))
        self.assertEqual(response(reply)[2][0][2], b"\x04")

    def test_counter_not_offered_is_no_such_object(self) -> None:
        reply = ptb.handle_snmp(request(self.preflight), FakePrinter(status_block(), counter=False))
        self.assertEqual(response(reply)[2][3][1], 0x80)

    def test_offline_printer_gets_no_answer_for_its_status(self) -> None:
        self.assertIsNone(ptb.handle_snmp(request(self.preflight), FakePrinter(None)))

    def test_identity_answers_without_the_printer(self) -> None:
        reply = ptb.handle_snmp(request([ptb.PRT_SERIAL, ptb.BROTHER_PJL]), FakePrinter(None))
        binds = response(reply)[2]
        self.assertEqual(binds[0][2], b"D5G123456")
        self.assertEqual(binds[1][2], b"MFG:Brother;CMD:PT-CBP;MDL:PT-D600;CLS:PRINTER;")

    def test_wrong_community_gets_no_answer(self) -> None:
        packet = request([HR_STATUS], community=b"private")
        self.assertIsNone(ptb.handle_snmp(packet, FakePrinter(status_block())))

    def test_snmpv1_unknown_oid_is_no_such_name(self) -> None:
        reply = ptb.handle_snmp(
            request([(1, 3, 6, 1, 9, 9)], version=0), FakePrinter(status_block())
        )
        self.assertEqual(response(reply)[1], 2)

    def test_get_next_walks_in_order(self) -> None:
        reply = ptb.handle_snmp(request([ptb.SYS_DESCR], pdu=0xA1), FakePrinter(status_block()))
        self.assertEqual(response(reply)[2][0][0], ptb.SYS_OBJECT_ID)

    def test_malformed_packet_raises_value_error(self) -> None:
        with self.assertRaises((ValueError, IndexError)):
            ptb.handle_snmp(b"\x30\x05\x02\x01", FakePrinter(status_block()))


def raster_job(pages: int) -> bytes:
    """A raster job as ptouch sends it; one raster line carries print-command bytes as data."""
    job = b"\x00" * 200 + b"\x1b@"
    for page in range(pages):
        job += b"\x1bia\x01" + b"\x1biz\x86\x01\x18\x00\x10\x00\x00\x00\x00\x00"
        job += b"\x1biM\x40" + b"\x1biA\x01" + b"\x1biK\x08" + b"\x1bid\x0e\x00" + b"M\x02"
        job += b"G\x03\x00\x02\x1a\x0c" + b"Z" + b"g\x00\x02\x0c\x1a"
        job += b"\x1a" if page == pages - 1 else b"\x0c"
    return job


class CommandStreamTest(unittest.TestCase):
    def test_counts_pages_not_data_bytes(self) -> None:
        stream = ptb.CommandStream()
        stream.feed(raster_job(3))
        self.assertEqual((stream.pages, stream.lost), (3, False))

    def test_chunk_boundaries_do_not_matter(self) -> None:
        job, calls = raster_job(2), []
        stream = ptb.CommandStream(on_page=lambda: calls.append(1))
        for i in range(len(job)):
            stream.feed(job[i : i + 1])
        self.assertEqual((stream.pages, len(calls)), (2, 2))

    def test_status_request_is_no_page(self) -> None:
        stream = ptb.CommandStream()
        stream.feed(b"\x1biS")
        self.assertEqual(stream.pages, 0)

    def test_unknown_command_stops_counting(self) -> None:
        stream = ptb.CommandStream()
        stream.feed(b"\x1b@\x99" + raster_job(1))
        self.assertEqual((stream.pages, stream.lost), (0, True))


class PrinterStateTest(unittest.TestCase):
    def test_completed_pages_count_and_close_the_job(self) -> None:
        printer = ptb.Printer()
        start = printer.count
        printer.page_sent()
        printer.page_sent()
        with printer.cond:
            self.assertTrue(printer._printing_locked())
        printer.on_data(status_block(kind=0x06, phase=0x01) + status_block(kind=0x01, phase=0x01))
        printer.on_data(status_block(kind=0x01, phase=0x01)[:10])  # split across two reads
        printer.on_data(status_block(kind=0x01, phase=0x01)[10:])
        printer.on_data(status_block(kind=0x06, phase=0x00))
        self.assertEqual(printer.count, start + 2)
        with printer.cond:
            self.assertFalse(printer._printing_locked())
        self.assertTrue(printer.counter_seen)

    def test_an_error_ends_the_job(self) -> None:
        printer = ptb.Printer()
        printer.page_sent()
        printer.on_status(status_block(kind=0x02, err2=0x10, width=0, media=0))
        self.assertEqual(printer.outstanding, 0)


class SnmpSendFailureTest(unittest.TestCase):
    """A reply that cannot be sent must not end the agent (spoofed or unreachable source)."""

    class Sock:
        def __init__(self, fail: Exception | None) -> None:
            self.fail, self.sent = fail, []

        def sendto(self, data: bytes, addr: Any) -> int:
            if self.fail is not None:
                raise self.fail
            self.sent.append((data, addr))
            return len(data)

    def setUp(self) -> None:
        self.printer = FakePrinter(status_block())
        self.packet = request([HR_STATUS])

    def test_a_reply_is_sent(self) -> None:
        sock = self.Sock(None)
        ptb.answer_snmp(sock, self.packet, ("192.0.2.9", 5000), self.printer)
        self.assertEqual(len(sock.sent), 1)

    def test_a_failing_send_is_survived_and_logged_once(self) -> None:
        sock = self.Sock(PermissionError(13, "Permission denied"))
        with self.assertLogs("ptouch-bridge", level="WARNING") as logs:
            for _ in range(3):
                ptb.answer_snmp(sock, self.packet, ("255.255.255.255", 5000), self.printer)
        self.assertEqual(len(logs.records), 1)


def connected_pair() -> tuple[socket.socket, socket.socket]:
    """A connected TCP pair on the loopback (the bridge sets TCP options on its socket)."""
    with socket.create_server(("127.0.0.1", 0)) as srv:
        client = socket.create_connection(srv.getsockname())
        server, _ = srv.accept()
    return server, client


class ConnectionLimitTest(unittest.TestCase):
    def test_excess_connections_are_closed_at_once(self) -> None:
        slots = threading.BoundedSemaphore(2)
        release = threading.Event()
        started: list[int] = []

        def handler(conn: socket.socket, _addr: Any) -> None:
            started.append(1)
            release.wait(5)
            conn.close()

        pairs = [connected_pair() for _ in range(3)]
        try:
            results = [ptb.dispatch_raw(c, ("192.0.2.9", 1), handler, slots) for c, _ in pairs]
            self.assertEqual(results, [True, True, False])
            pairs[2][1].settimeout(1)
            self.assertEqual(pairs[2][1].recv(1), b"")  # the third was closed
        finally:
            release.set()
            for c, d in pairs:
                c.close()
                d.close()

    def test_a_finished_connection_frees_its_slot(self) -> None:
        slots = threading.BoundedSemaphore(1)
        done = threading.Event()

        def handler(conn: socket.socket, _addr: Any) -> None:
            conn.close()
            done.set()

        a, b = connected_pair()
        self.assertTrue(ptb.dispatch_raw(a, ("192.0.2.9", 1), handler, slots))
        self.assertTrue(done.wait(2))
        for _ in range(200):  # the slot is released just after the handler returns
            if slots.acquire(blocking=False):
                slots.release()
                break
            time.sleep(0.01)
        c, d = connected_pair()
        self.assertTrue(ptb.dispatch_raw(c, ("192.0.2.9", 1), handler, slots))
        for x in (b, d):
            x.close()


class RawSessionLimitsTest(unittest.TestCase):
    """A client must not hold the printer: first-byte timeout and a total job deadline."""

    def setUp(self) -> None:
        self.printer = ptb.Printer()
        self.sink_r, self.sink_w = os.pipe()  # stands in for the USB device
        self.printer.fd = self.sink_w
        self.addCleanup(os.close, self.sink_r)
        self.addCleanup(os.close, self.sink_w)
        self.saved = (ptb.RAW_FIRST_BYTE_TIMEOUT_S, ptb.RAW_IDLE_TIMEOUT_S, ptb.RAW_JOB_DEADLINE_S)
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        ptb.RAW_FIRST_BYTE_TIMEOUT_S, ptb.RAW_IDLE_TIMEOUT_S, ptb.RAW_JOB_DEADLINE_S = self.saved

    def run_session(self, client_actions: Any) -> float:
        server, client = connected_pair()
        self.addCleanup(client.close)
        t = threading.Thread(target=client_actions, args=(client,), daemon=True)
        start = time.monotonic()
        t.start()
        self.printer.handle_raw(server, ("192.0.2.9", 1))
        elapsed = time.monotonic() - start
        self.assertFalse(self.printer.op_lock.locked())
        return elapsed

    def test_a_silent_client_is_dropped_after_the_first_byte_timeout(self) -> None:
        ptb.RAW_FIRST_BYTE_TIMEOUT_S, ptb.RAW_IDLE_TIMEOUT_S, ptb.RAW_JOB_DEADLINE_S = 0.3, 5, 5
        elapsed = self.run_session(lambda _c: time.sleep(2))
        self.assertLess(elapsed, 1.5)

    def test_a_slow_drip_client_ends_at_the_job_deadline(self) -> None:
        ptb.RAW_FIRST_BYTE_TIMEOUT_S, ptb.RAW_IDLE_TIMEOUT_S, ptb.RAW_JOB_DEADLINE_S = 1, 1, 0.5

        def drip(c: socket.socket) -> None:
            try:
                for _ in range(40):  # a byte every 0.1 s would reset a per-byte idle timeout
                    c.sendall(b"\x00")
                    time.sleep(0.1)
            except OSError:
                pass

        elapsed = self.run_session(drip)
        self.assertLess(elapsed, 1.5)

    def test_a_normal_job_is_written_to_the_printer(self) -> None:
        ptb.RAW_FIRST_BYTE_TIMEOUT_S, ptb.RAW_IDLE_TIMEOUT_S, ptb.RAW_JOB_DEADLINE_S = 2, 2, 5
        job = raster_job(1)

        def send(c: socket.socket) -> None:
            c.sendall(job)
            c.shutdown(socket.SHUT_WR)

        self.run_session(send)
        self.assertEqual(os.read(self.sink_r, 65536)[: len(job)], job)


class SlowPeerTest(unittest.TestCase):
    def test_a_peer_that_does_not_read_is_dropped_not_waited_for(self) -> None:
        saved = ptb.SINK_SEND_TIMEOUT_S
        ptb.SINK_SEND_TIMEOUT_S = 0.2
        self.addCleanup(setattr, ptb, "SINK_SEND_TIMEOUT_S", saved)
        printer = ptb.Printer()
        server, client = connected_pair()
        self.addCleanup(client.close)
        self.addCleanup(server.close)
        client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        server.setblocking(False)
        for _ in range(8):  # the kernel opens a little room after a pause: fill again
            with contextlib.suppress(BlockingIOError):
                while True:
                    server.send(b"x")  # fill the buffer to the last byte: the peer never reads
            time.sleep(0.1)
        # The session thread gives its socket a timeout (30 s after data); send() then polls for
        # up to that long even with MSG_DONTWAIT, and the reader must not wait for it.
        server.settimeout(30)
        printer.sink = server
        start = time.monotonic()
        reader = threading.Thread(
            target=printer.on_data, args=(status_block(kind=0x06, phase=0x00),), daemon=True
        )
        reader.start()
        reader.join(5)
        self.assertFalse(reader.is_alive(), "the reader waited for the socket timeout")
        self.assertLess(time.monotonic() - start, 1.5)
        self.assertIsNone(printer.sink)
        client.settimeout(1)
        with contextlib.suppress(OSError):  # drain, then the dropped peer sees the end
            while client.recv(65536):
                pass

    def test_a_reading_peer_gets_the_status_block(self) -> None:
        printer = ptb.Printer()
        server, client = connected_pair()
        self.addCleanup(client.close)
        self.addCleanup(server.close)
        printer.sink = server
        printer.on_data(status_block())
        client.settimeout(1)
        self.assertEqual(len(client.recv(64)), 32)
        self.assertIs(printer.sink, server)


class SinkCloseLogTest(unittest.TestCase):
    """A client that closes after the job is a normal close; a stalled one is a warning (#495)."""

    def test_a_client_that_closed_after_the_job_is_logged_at_info(self) -> None:
        printer = ptb.Printer()
        server, client = connected_pair()
        self.addCleanup(server.close)
        printer.sink = server
        client.close()  # the hub closes the connection once it has sent the job
        with self.assertLogs("ptouch-bridge", level="DEBUG") as logs:
            for _ in range(5):  # the first send after the peer's close may still succeed
                printer.on_data(status_block())
                if printer.sink is None:
                    break
        self.assertIsNone(printer.sink)
        levels = {r.levelname for r in logs.records}
        self.assertNotIn("WARNING", levels, [r.getMessage() for r in logs.records])
        self.assertIn("INFO", levels)

    def test_a_client_that_stops_reading_mid_job_is_still_a_warning(self) -> None:
        saved = ptb.SINK_SEND_TIMEOUT_S
        ptb.SINK_SEND_TIMEOUT_S = 0.2
        self.addCleanup(setattr, ptb, "SINK_SEND_TIMEOUT_S", saved)
        printer = ptb.Printer()
        server, client = connected_pair()
        self.addCleanup(client.close)
        self.addCleanup(server.close)
        client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        server.setblocking(False)
        for _ in range(8):
            with contextlib.suppress(BlockingIOError):
                while True:
                    server.send(b"x")
            time.sleep(0.1)
        server.settimeout(30)
        printer.sink = server
        with self.assertLogs("ptouch-bridge", level="DEBUG") as logs:
            printer.on_data(status_block(kind=0x06, phase=0x00))
        self.assertIsNone(printer.sink)
        self.assertIn("WARNING", {r.levelname for r in logs.records})


class ServiceUnitTest(unittest.TestCase):
    """The unit's DeviceAllow must name a group of /proc/devices, or the closed device policy
    denies the printer (usblp registers its nodes under major 180, which is called ``usb``)."""

    unit = (Path(__file__).resolve().parent / "ptouch-bridge.service").read_text()

    def test_device_allow_names_the_usb_group_not_usblp(self) -> None:
        allows = [
            line.split("=", 1)[1].strip()
            for line in self.unit.splitlines()
            if line.startswith("DeviceAllow=")
        ]
        self.assertEqual(allows, ["char-usb rw"])

    def test_the_group_exists_on_a_machine_with_usb_character_devices(self) -> None:
        try:
            devices = Path("/proc/devices").read_text()
        except OSError:
            self.skipTest("no /proc/devices")
        if " usb\n" not in devices:
            self.skipTest("this kernel has no usb character devices")
        self.assertIn("180 usb", devices)


def full_pipe() -> tuple[int, int]:
    """(read end, write end) of a non-blocking pipe filled to the last byte: a printer that has
    stopped accepting data. The read end is never read."""
    r, w = os.pipe()
    os.set_blocking(w, False)
    with contextlib.suppress(BlockingIOError):
        while True:
            os.write(w, b"x" * 4096)
    with contextlib.suppress(BlockingIOError):
        while True:
            os.write(w, b"x")
    return r, w


class StuckPrinterTest(unittest.TestCase):
    """A printer that stops accepting data must not hold the locks forever."""

    def setUp(self) -> None:
        self.printer = ptb.Printer()
        r, w = full_pipe()
        self.addCleanup(os.close, r)
        self.addCleanup(os.close, w)
        self.printer.fd = w

    def run_with_limit(self, target: Any, limit: float = 5.0) -> bool:
        """True when *target* returned within *limit* seconds."""
        t = threading.Thread(target=target, daemon=True)
        t.start()
        t.join(limit)
        return not t.is_alive()

    def test_write_gives_up_at_its_deadline(self) -> None:
        errors: list[OSError] = []
        start = time.monotonic()

        def write() -> None:
            try:
                self.printer.write(b"y" * 64, deadline=start + 0.3)
            except OSError as exc:
                errors.append(exc)

        self.assertTrue(self.run_with_limit(write))
        self.assertEqual(len(errors), 1)
        self.assertGreaterEqual(time.monotonic() - start, 0.25)  # it waited for the printer
        self.assertFalse(self.printer.write_lock.locked())

    def test_a_status_request_does_not_wait_forever_either(self) -> None:
        saved = ptb.WRITE_TIMEOUT_S
        ptb.WRITE_TIMEOUT_S = 0.3
        self.addCleanup(setattr, ptb, "WRITE_TIMEOUT_S", saved)
        self.assertTrue(self.run_with_limit(lambda: self.printer.current_status()))
        self.assertFalse(self.printer.write_lock.locked())
        self.assertFalse(self.printer.op_lock.locked())

    def test_a_session_ends_at_the_job_deadline_and_frees_the_printer(self) -> None:
        saved = (ptb.RAW_FIRST_BYTE_TIMEOUT_S, ptb.RAW_IDLE_TIMEOUT_S, ptb.RAW_JOB_DEADLINE_S)
        ptb.RAW_FIRST_BYTE_TIMEOUT_S, ptb.RAW_IDLE_TIMEOUT_S, ptb.RAW_JOB_DEADLINE_S = 2, 2, 0.5
        self.addCleanup(self._restore, saved)
        server, client = connected_pair()
        self.addCleanup(client.close)
        client.sendall(raster_job(1))
        self.assertTrue(
            self.run_with_limit(lambda: self.printer.handle_raw(server, ("192.0.2.9", 1)), 8)
        )
        self.assertFalse(self.printer.op_lock.locked())
        self.assertFalse(self.printer.write_lock.locked())

    @staticmethod
    def _restore(saved: tuple[float, float, float]) -> None:
        ptb.RAW_FIRST_BYTE_TIMEOUT_S, ptb.RAW_IDLE_TIMEOUT_S, ptb.RAW_JOB_DEADLINE_S = saved


class DeviceReadTest(unittest.TestCase):
    def test_the_device_is_opened_non_blocking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fifo = str(Path(tmp) / "lp0")
            os.mkfifo(fifo)
            saved = ptb.DEVICE
            ptb.DEVICE = fifo
            self.addCleanup(setattr, ptb, "DEVICE", saved)
            printer = ptb.Printer()
            fd = printer._ensure_open()
            self.assertIsNotNone(fd)
            self.addCleanup(os.close, fd)
            self.assertFalse(os.get_blocking(fd))

    def test_nothing_to_read_is_not_an_error(self) -> None:
        r, w = os.pipe()
        os.set_blocking(r, False)
        self.addCleanup(os.close, r)
        self.addCleanup(os.close, w)
        printer = ptb.Printer()
        start = time.monotonic()
        self.assertEqual(printer.read_some(r, 0.2), b"")
        self.assertLess(time.monotonic() - start, 1.5)

    def test_data_is_returned(self) -> None:
        r, w = os.pipe()
        os.set_blocking(r, False)
        self.addCleanup(os.close, r)
        self.addCleanup(os.close, w)
        os.write(w, b"abc")
        self.assertEqual(ptb.Printer().read_some(r, 0.2), b"abc")


class StartupWarningTest(unittest.TestCase):
    """The bridge has no login: it says so in the log when it listens on every interface."""

    def test_binding_all_interfaces_logs_one_warning_that_points_to_the_readme(self) -> None:
        with self.assertLogs("ptouch-bridge", level="WARNING") as logs:
            ptb.warn_if_exposed("0.0.0.0")
        self.assertEqual(len(logs.records), 1)
        message = logs.records[0].getMessage()
        self.assertIn("all interfaces", message)
        self.assertIn("Who can print", message)

    def test_a_specific_address_logs_nothing(self) -> None:
        with self.assertNoLogs("ptouch-bridge", level="WARNING"):
            ptb.warn_if_exposed("192.0.2.30")


class PartialWriteTest(unittest.TestCase):
    """A write that stops halfway: the printer never got the print command at the end."""

    class HalfWritePrinter(ptb.Printer):
        def __init__(self) -> None:
            super().__init__()
            self.fd = 1  # "connected"; write() is replaced below
            self.writes: list[bytes] = []

        def write(self, data: bytes, deadline: float | None = None) -> None:  # noqa: ARG002
            self.writes.append(bytes(data))
            if len(self.writes) == 1:  # the job: half of it goes through
                raise ptb.PrinterWriteError(
                    errno.ETIMEDOUT, "printer does not accept data", len(data) // 2
                )

    def run_job(self, job: bytes) -> PartialWriteTest.HalfWritePrinter:
        printer = self.HalfWritePrinter()
        server, client = connected_pair()
        self.addCleanup(client.close)
        client.sendall(job)
        client.shutdown(socket.SHUT_WR)
        printer.handle_raw(server, ("192.0.2.9", 1))
        return printer

    def test_the_printer_is_reset_and_the_unsent_page_is_not_counted(self) -> None:
        job = b"Z" * 200 + b"\x1a"  # ends with a print command, the write stops halfway
        printer = self.run_job(job)
        self.assertEqual(printer.writes[1:], [ptb.RESET])
        self.assertEqual(printer.outstanding, 0)
        with printer.cond:
            self.assertFalse(printer._printing_locked())

    def test_a_job_that_was_written_whole_is_not_reset(self) -> None:
        printer = self.HalfWritePrinter()
        printer.write = lambda data, _deadline=None: printer.writes.append(bytes(data))  # type: ignore[method-assign]
        server, client = connected_pair()
        self.addCleanup(client.close)
        client.sendall(b"Z" * 200 + b"\x1a")
        client.shutdown(socket.SHUT_WR)
        printer.handle_raw(server, ("192.0.2.9", 1))
        self.assertEqual(len(printer.writes), 1)
        self.assertEqual(printer.outstanding, 1)  # the page is on its way


INIT = b"\x1b@" + b"\x1b\x69\x7a" + b"\x00" * 10  # ESC @, ESC i z (print information)
PRINT = b"\x1a"


class JobStateTest(unittest.TestCase):
    """Whether a job is complete is read from the parser, never from the last byte received."""

    # (name, bytes, incomplete)
    CASES: ClassVar[list[tuple[str, bytes, bool]]] = [
        ("complete print command", INIT + b"G\x02\x00ab" + PRINT, False),
        ("print without feed", INIT + b"G\x02\x00ab" + b"\x0c", False),
        ("raster line ending in 0x1a, no print command", INIT + b"G\x03\x00ab\x1a", True),
        ("raster payload cut at 0x1a", INIT + b"G\x10\x00\x1a", True),
        ("raster payload cut at 0x0c", INIT + b"G\x10\x00\x0c", True),
        ("truncated raster header", INIT + b"G\x10", True),
        ("rasters but no print command", INIT + b"G\x02\x00ab", True),
        ("init only", b"\x1b@", False),
        ("status request only", b"\x1biS", False),
    ]

    def test_the_parser_state_of_each_ending(self) -> None:
        for name, data, incomplete in self.CASES:
            with self.subTest(name):
                stream = ptb.CommandStream()
                stream.feed(data)
                self.assertEqual(stream.incomplete, incomplete)

    def test_a_job_fed_in_pieces_is_judged_alike(self) -> None:
        for name, data, incomplete in self.CASES:
            with self.subTest(name):
                stream = ptb.CommandStream()
                for i in range(len(data)):
                    stream.feed(data[i : i + 1])
                self.assertEqual(stream.incomplete, incomplete)


class ResetOnEndTest(unittest.TestCase):
    """The printer is reset exactly when a session ends in the middle of a job."""

    class Recording(ptb.Printer):
        def __init__(self) -> None:
            super().__init__()
            self.fd = 1
            self.writes: list[bytes] = []

        def write(self, data: bytes, deadline: float | None = None) -> None:  # noqa: ARG002
            self.writes.append(bytes(data))

    def session(self, data: bytes, *, silent: bool) -> list[bytes]:
        saved = (ptb.RAW_FIRST_BYTE_TIMEOUT_S, ptb.RAW_IDLE_TIMEOUT_S, ptb.RAW_JOB_DEADLINE_S)
        ptb.RAW_FIRST_BYTE_TIMEOUT_S, ptb.RAW_IDLE_TIMEOUT_S, ptb.RAW_JOB_DEADLINE_S = 0.3, 0.3, 5
        self.addCleanup(self._restore, saved)
        printer = self.Recording()
        server, client = connected_pair()
        self.addCleanup(client.close)
        client.sendall(data)
        if not silent:
            client.shutdown(socket.SHUT_WR)  # the client disconnects
        printer.handle_raw(server, ("192.0.2.9", 1))  # silent: it ends by the idle timeout
        return printer.writes[1:]

    @staticmethod
    def _restore(saved: tuple[float, float, float]) -> None:
        ptb.RAW_FIRST_BYTE_TIMEOUT_S, ptb.RAW_IDLE_TIMEOUT_S, ptb.RAW_JOB_DEADLINE_S = saved

    def test_reset_exactly_when_the_job_is_incomplete_after_a_disconnect(self) -> None:
        for name, data, incomplete in JobStateTest.CASES:
            with self.subTest(name):
                self.assertEqual(
                    self.session(data, silent=False), [ptb.RESET] if incomplete else []
                )

    def test_reset_exactly_when_the_job_is_incomplete_after_a_timeout(self) -> None:
        for name, data, incomplete in JobStateTest.CASES:
            with self.subTest(name):
                self.assertEqual(self.session(data, silent=True), [ptb.RESET] if incomplete else [])


if __name__ == "__main__":
    unittest.main()
