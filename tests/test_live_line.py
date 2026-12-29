"""The open line to GD Quiet's server that says when a friend's message is there (live_line.py). Never
online: the WebSocket is made up here."""

from __future__ import annotations

import sys
import threading
import time
import unittest
from pathlib import Path
from queue import Queue

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import _isolation  # noqa: E402,F401

import live_line as L  # noqa: E402


class FakeSocket:
    def __init__(self) -> None:
        self.comes: Queue = Queue()
        self.sent: list = []
        self.closed = False

    def receive(self):
        return self.comes.get(timeout=10)

    def send(self, text) -> bool:
        self.sent.append(text)
        return True

    def hang_up(self) -> None:
        self.comes.put(None)

    def close(self) -> None:
        self.closed = True


class LineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sockets: list = []
        self.keys: list = []
        self.new = 0
        self.problem: Exception | None = None
        self.line = L.Line(self.said, "GDQuiet/9.9.9", self.opener)
        self.addCleanup(self.line.close)

    def said(self) -> None:
        self.new += 1

    def opener(self, key, agent):
        self.keys.append((key, agent))
        if self.problem:
            raise self.problem
        self.sockets.append(FakeSocket())
        return self.sockets[-1]

    def until(self, true) -> None:
        for _ in range(500):
            if true():
                return
            time.sleep(0.01)
        self.fail("it never happened")

    def start(self, now: float = 0.0):
        self.line.follow("me", lambda: "key", now)
        self.until(lambda: self.line.open and self.new)
        self.line._call.since = self.line._call.heard = now + 0.001   # (the test's own clock)
        return self.sockets[-1]

    def test_it_says_when_to_ask_also_as_it_opens(self) -> None:
        socket = self.start()
        self.assertEqual((self.keys, self.new), ([("key", "GDQuiet/9.9.9")], 1))
        for said in ("new", "pong", "something", "new"):
            socket.comes.put(said)
        self.until(lambda: self.new == 3)
        for t in range(1, 80):
            self.line.follow("me", lambda: "key", t)
        self.assertEqual(len(self.sockets), 1)

    def test_nobody_signed_in_no_line(self) -> None:
        self.line.follow("", lambda: "key", 0)
        self.assertEqual(self.keys, [])
        socket = self.start(1)
        self.line.follow("", lambda: "key", 2)
        self.until(lambda: socket.closed)
        self.assertFalse(self.line.open)
        self.line.follow("", lambda: "key", 99)
        self.assertEqual(len(self.sockets), 1)

    def test_someone_else_gets_a_line_of_their_own(self) -> None:
        socket = self.start()
        self.line.follow("you", lambda: "theirs", 1)
        self.until(lambda: socket.closed and len(self.sockets) == 2)
        self.assertEqual(self.keys[-1][0], "theirs")

    def test_a_line_that_died_without_a_word_is_opened_again(self) -> None:
        socket = self.start()
        for t in range(1, int(L.PING_S) + 5):
            self.line.follow("me", lambda: "key", t)
        self.until(lambda: socket.sent == ["ping"])
        self.line._call.heard = L.PING_S + 6.0                       # "pong"
        for t in range(int(L.PING_S) + 5, int(L.PING_S) + 40):
            self.line.follow("me", lambda: "key", t)
        self.assertTrue(self.line.open)
        t, end = L.PING_S + 40, 2 * L.PING_S + L.PONG_S + 5
        while t < end:                                               # no answer this time
            self.line.follow("me", lambda: "key", t)
            t += 1
        self.until(lambda: len(self.sockets) == 2 and socket.closed)

    def test_after_the_pc_slept(self) -> None:
        self.start()
        self.line.follow("me", lambda: "key", 1)
        self.line.follow("me", lambda: "key", 5000)
        self.assertFalse(self.line.open)
        self.line.follow("me", lambda: "key", 5001.5)
        self.until(lambda: len(self.sockets) == 2)

    def tries(self, until: int) -> int:
        """How often it's tried in `until` seconds."""
        for t in range(0, until, 2):
            self.line.follow("me", lambda: "key", t)
            call = self.line._call
            if call is not None:
                self.until(lambda: call.over)
        return len(self.keys)

    def test_no_internet_it_tries_less_and_less(self) -> None:
        self.problem = OSError("no internet")
        first = self.tries(120)
        self.assertTrue(3 <= first <= 6, first)

    def test_a_no_from_the_server_isnt_asked_about_again_soon(self) -> None:
        self.problem = L.Refused(401, "no line")
        self.assertEqual(self.tries(600), 1)

    def test_a_line_the_server_ended_comes_back_soon(self) -> None:
        socket = self.start()
        self.line.follow("me", lambda: "key", 80)
        socket.comes.put(None)                     # (it was updated)
        self.until(lambda: not self.line.open)
        for t in range(81, 100):
            self.line.follow("me", lambda: "key", t)
        self.until(lambda: len(self.sockets) == 2)

    def test_follow_never_waits(self) -> None:
        gate = threading.Event()
        self.addCleanup(gate.set)
        line = L.Line(self.said, "x", lambda key, agent: gate.wait(10) and FakeSocket())
        before = time.monotonic()
        for t in range(50):
            line.follow("me", lambda: "key", t)
        line.close()
        self.assertLess(time.monotonic() - before, 2.0)


if __name__ == "__main__":
    unittest.main()
