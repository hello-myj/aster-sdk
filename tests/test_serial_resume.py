"""Run the actual sender and line parser against a scripted, virtual-time peer."""
from contextlib import redirect_stderr
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import aster_send


class Peer:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.now = 0.0
        self.headers = []
        self.frames = []
        self.pending = b""

    def write(self, data):
        if data.startswith(b"ASTERPUT "):
            self.headers.append(int(data.split()[-1]))
        else:
            self.frames.append(data)
        reply = next(self.replies)
        delay, self.pending = reply if isinstance(reply, tuple) else (0, reply)
        self.at = self.now + delay
        return len(data)

    def flush(self):
        pass

    def reset_input_buffer(self):
        self.pending = b""

    @property
    def in_waiting(self):
        return len(self.pending) if self.now >= self.at else 0

    def read(self, count):
        if not self.in_waiting:
            self.now += 0.2
            return b""
        data, self.pending = self.pending[:count], self.pending[count:]
        return data

    def send(self, payload, **options):
        with (patch.object(aster_send, "_probe", return_value="PONG sd=1"),
              patch.object(aster_send.time, "sleep"),
              patch.object(aster_send.time, "monotonic", side_effect=lambda: self.now),
              redirect_stderr(io.StringIO())):
            return aster_send.send_file("memory", "a.ast", connection=self, data=payload, **options)


class Resume(unittest.TestCase):
    def test_resume_after_device_read_timeout(self):
        # Both firmware backends wait 30 seconds before reporting durable bytes.
        for n in (512, 900):
            with self.subTest(n=n):
                peer = Peer([b"ACK 0\n", (30.1, b"RESUME 512\n")] +
                            ([b"ACK 512\n"] if n > 512 else []) + [b"OK\n"])
                data = bytes(range(256)) * 3 + b"." * 132
                self.assertEqual(peer.send(data[:n]), "OK")
                self.assertEqual(peer.headers, [0, 512])
                self.assertEqual(b"".join(peer.frames), data[:n])

    def test_complete_recheck_uses_verdict_budget(self):
        n = 1024 * 1024 + 1
        replies = [f"ACK {off}\r\n".encode() for off in range(0, n, 512)]
        peer = Peer(replies + [(55, f"RESUME {n}\n".encode()), (55, b"OK\n")])
        self.assertEqual(peer.send(b"x" * n), "OK")
        self.assertEqual(peer.headers, [0, n])

    def test_explicit_timeout_stops_without_replaying(self):
        for replies, options in [([(2, b"ACK 0\n")], {"ack_tmo": 1}),
                                 ([b"ACK 0\n", (2, b"OK\n")], {"wait": 1})]:
            with self.subTest(options=options):
                peer = Peer(replies)
                with self.assertRaises(TimeoutError):
                    peer.send(b"x", **options)
                self.assertEqual(peer.headers, [0])

    def test_short_writes_stop_before_advancing(self):
        for short in ("header", "frame"):
            with self.subTest(short=short):
                peer = Peer([b"ACK 0\n", b"ACK 512\n"])
                write = peer.write

                def short_write(packet):
                    n = write(packet)
                    return n - 1 if packet.startswith(b"ASTERPUT ") == (short == "header") else n

                with patch.object(peer, "write", short_write), self.assertRaisesRegex(
                        RuntimeError, "short ASTERPUT write"):
                    peer.send(b"x" * 600)
                self.assertEqual(peer.headers, [0])
                self.assertEqual(len(peer.frames), int(short == "frame"))

    def test_reject_impossible_offsets_and_early_success(self):
        for replies in ([b"OK\n"], [b"ACK 1\n"], [b"RESUME 900\n"],
                        [b"ACK 0\n", b"RESUME 513\n"],
                        [b"ACK 0\n", b"RESUME 100\n", b"ACK 101\n"],
                        [b"ACK 0\n", b"RESUME 100\n", b"OK\n"]):
            with self.subTest(replies=replies):
                with self.assertRaisesRegex(RuntimeError, "ASTERPUT"):
                    Peer(replies).send(b"x" * 900)

    def test_resume_after_clamp_uses_latest_durable_position(self):
        peer = Peer([b"ACK 0\n", b"RESUME 400\n", b"ACK 0\n", b"RESUME 100\n",
                     b"ACK 100\n", b"ACK 612\n", b"OK\n"])
        data = bytes(range(250)) * 3
        self.assertEqual(peer.send(data), "OK")
        self.assertEqual(peer.headers, [0, 400, 100])
        self.assertEqual(peer.frames, [data[:512], data[:512], data[100:612], data[612:]])

    def test_no_progress_consumes_retry_budget(self):
        for offsets in ([0] * 9, [100, 0] * 5):
            with self.subTest(offsets=offsets):
                peer = Peer([line for pos in offsets
                             for line in (b"ACK 0\n", f"RESUME {pos}\n".encode())])
                with self.assertRaises(aster_send.RetryError):
                    peer.send(b"x" * 600, retries=1)
                self.assertEqual(len(peer.headers), len(offsets))

    def test_crc_error_restarts_from_zero_with_a_bound(self):
        peer = Peer([b"ACK 0\n", b"RESUME 100\n", b"ACK 100\n", b"ERR retry\n",
                     b"ACK 0\n", b"ERR retry\n"])
        with self.assertRaises(aster_send.RetryError):
            peer.send(b"x" * 200, retries=2)
        self.assertEqual(peer.headers, [0, 100, 0])

    def test_fragmented_logs_and_embedded_prompts_cannot_confirm(self):
        for prefix, suffix in [(b"I (123) other: ", b"OK"),
                               (b"O", b"K"),
                               (b"", b"W demo: aster:~$ OK")]:
            with self.subTest(prefix=prefix, suffix=suffix):
                peer = Peer([b"ACK 0\n" + prefix, suffix + b"\nERR -5\n"])
                self.assertEqual(peer.send(b"x"), "ERR -5")

    def test_split_redraw_and_fresh_buffer_after_resume(self):
        peer = Peer([b"ACK 0\n\x1b[32mast", b"er:~$ \x1b[mRESUME 100\nold log prefix ",
                     b"ACK 0\n", b"OK\n"])
        self.assertEqual(peer.send(b"x" * 100), "OK")
        self.assertEqual(peer.headers, [0, 100])
        self.assertEqual(peer.frames, [b"x" * 100] * 2)

    def test_fragmented_usb_ack_and_shared_prompts(self):
        class Fragments(Peer):
            @property
            def in_waiting(self):
                return min(super().in_waiting, chunk)

        for chunk in (1, 2, 7, 64):
            with self.subTest(chunk=chunk):
                peer = Fragments([b"\x1b[32master:~$ \x1b[mACK 0\r\n",
                                  b"\r\nACK 512\r\n", b"\x1b[9D\x1b[JOK\r\n"])
                self.assertEqual(peer.send(b"x" * 513), "OK")
                self.assertEqual([len(frame) for frame in peer.frames], [512, 1])

    def test_continuous_logs_cannot_extend_the_reply_burst(self):
        log = b"I boot: xxxxxxx\n"

        class NoisyPeer(Peer):
            def read(self, count):
                data = super().read(count)
                self.pending += log * 4
                self.now += 0.001
                return data

        for reply in ("ACK 0", "OK"):
            peer = NoisyPeer([reply.encode() + b"\n" + log * 10])
            peer.write(b"ASTERPUT test 1 00000000 0\n")
            with patch.object(aster_send.time, "monotonic", side_effect=lambda: peer.now):
                self.assertEqual(aster_send._token(peer, 0.05), reply)
            self.assertEqual(peer.pending, log * 12)  # Three reads, no newly arrived log consumed.

    def test_coalesced_responses_do_not_confirm_a_future_frame(self):
        # Also place OK immediately beyond the sender's 64-byte read boundary.
        for log in [b"", b"i" * 57 + b"\n"]:
            peer = Peer([log + b"ACK 0\nOK\n"])
            with self.assertRaisesRegex(RuntimeError, "ASTERPUT"):
                peer.send(b"x")
            self.assertFalse(peer.frames)
        peer = Peer([b"ACK 0\n", b"ACK 512\nRESUME 512\n", b"ACK 512\n", b"OK\n"])
        self.assertEqual(peer.send(b"x" * 700), "OK")
        self.assertEqual(peer.headers, [0, 512])
        self.assertEqual([len(frame) for frame in peer.frames], [512, 188])


if __name__ == "__main__":
    unittest.main()
