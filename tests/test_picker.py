"""Choosing between places in a real terminal."""

import fcntl
import os
import pathlib
import pty
import select
import struct
import subprocess
import termios
import time

import pyte
import pytest

UP, DOWN, ESC, ENTER, CTRL_C, CTRL_D, DELETE, PAGE_DOWN = "\x1b[A", "\x1b[B", "\x1b", "\r", "\x03", "\x04", "\x7f", "\x1b[6~"
FSS = "Flinders Street Station"


class Terminal:
    def __init__(self, ptv, *args, columns=80, rows=24, out=None):
        self.fd, theirs = pty.openpty()
        fcntl.ioctl(theirs, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
        env = {**ptv.environment(), "TERM": "xterm-256color"}
        self.process = subprocess.Popen([ptv.program, *args], stdin=theirs, stdout=open(out, "w") if out else theirs, stderr=theirs, env=env)
        os.close(theirs)
        self.screen = pyte.Screen(columns, rows)
        self.stream = pyte.ByteStream(self.screen)

    @property
    def text(self):
        return "\n".join(line.rstrip() for line in self.screen.display).rstrip()

    def until(self, there):
        """Reads the screen until `there` holds."""
        end = time.monotonic() + 15
        while time.monotonic() < end:
            if there(self.text):
                return self.text
            if select.select([self.fd], [], [], .1)[0]:
                try:
                    data = os.read(self.fd, 65536)
                except OSError:
                    break
                if not data:
                    break
                self.stream.feed(data)
        assert there(self.text), f"the screen never got there:\n{self.text}"
        return self.text

    def shows(self, text):
        return self.until(lambda screen: text in screen)

    def press(self, *keys):
        for key in keys:
            os.write(self.fd, key.encode())

    def ends(self):
        """What it ends with, once everything it wrote is on the screen."""
        try:
            while data := os.read(self.fd, 65536):
                self.stream.feed(data)
        except OSError:
            pass
        os.close(self.fd)
        return self.process.wait(15)


@pytest.fixture
def ask(ptv):
    return lambda *args, **k: Terminal(ptv, "plan", *args, FSS, "--no-disruptions", **k)


def chosen(screen):
    return next(line for line in screen.splitlines() if line.startswith("› "))


def test_the_suburb_and_then_the_stop(ask):
    t = ask("Church St")
    first = t.shows("Which suburb is Church St in?")
    # The suburb with the most stops comes first.
    assert chosen(first).startswith("› Brighton") and "2 stops" in chosen(first)
    t.press(ENTER)
    t.shows("Where on Church St, Brighton?")
    assert "Any of these" in chosen(t.text) and "Church St/Bay St" in t.text
    t.press(ESC)
    t.shows("Which suburb")
    t.press("cre")
    t.until(lambda s: "Cremorne" in s and "Brighton" not in s)
    t.press(ENTER)
    # Nothing leaves from the last stop on the 78.
    assert t.ends() == 1 and "no trip" in t.text and "Which suburb" not in t.text


def test_the_answer_replaces_the_question(ptv):
    t = Terminal(ptv, "timetable", "Church St", "--limit", "1")
    t.shows("Which suburb")
    # Words can come in any order, and from the street or the suburb.
    for typed in ("rich", " ", "brid"):
        t.press(typed)
        time.sleep(.1)
    t.until(lambda s: "rich brid" in s and "Richmond" in s and "Brighton" not in s)
    t.press(ENTER)
    assert t.ends() == 0 and "Which" not in t.text and "Bridge Rd/Church St" in t.text


def test_moving_about(ask):
    t = ask("Church St")
    names = [line[2:].split("  ")[0] for line in t.shows("Which suburb").splitlines()[1:5]]
    # Keys it has no use for do nothing.
    t.press(DOWN, PAGE_DOWN, DOWN)
    t.until(lambda s: chosen(s).startswith(f"› {names[2]}"))
    t.press(UP * 9)
    t.until(lambda s: chosen(s).startswith(f"› {names[0]}"))
    t.press(DOWN * 9)
    t.until(lambda s: chosen(s).startswith(f"› {names[-1]}"))
    t.press("zzz")
    t.shows("Nothing matches")
    t.press(ENTER, DELETE * 3)
    t.until(lambda s: chosen(s).startswith(f"› {names[0]}") if "› " in s else False)
    t.press(CTRL_C)
    assert t.ends() == 1 and "no place was chosen" in t.text


@pytest.mark.parametrize("keys", [[ENTER, ENTER], [ESC], [CTRL_C], [CTRL_D], ["x", ESC, ESC]])
def test_the_terminal_is_left_as_it_was(ptv, keys):
    t = Terminal(ptv, "timetable", "Church St", "--limit", "1")
    t.shows("Which suburb")
    typing = lambda: termios.tcgetattr(t.fd)[3] & (termios.ECHO | termios.ICANON)
    assert not typing()
    for key in keys:
        t.press(key)
        time.sleep(.1)
    t.until(lambda _: typing() == termios.ECHO | termios.ICANON)
    t.ends()


def test_a_small_window(ask):
    t = ask("Church St", columns=30, rows=5)
    screen = t.shows("more")
    assert all(len(line) <= 30 for line in screen.splitlines()) and screen.count("\n") < 5
    # The list scrolls, and stays full to its end.
    t.press(DOWN * 9)
    last = t.until(lambda s: "more" not in s).splitlines()[1:]
    assert len(last) == 2 and last[1].startswith("› ")
    t.press(CTRL_C)
    assert t.ends() == 1


def test_colour_changes_no_words(ptv):
    trip = ("plan", "--no-disruptions", "Glen Waverley Station", "Richmond Station")
    plain = ptv(*trip).out.rstrip()
    # The longest line just fits, so it wraps if the codes for colours count as letters.
    longest = max(len(line) for line in plain.splitlines())
    assert longest >= 60
    t = Terminal(ptv, *trip, columns=longest)
    assert t.ends() == 0 and t.text == plain


def test_the_answer_can_go_to_a_file(ptv, tmp_path):
    t = Terminal(ptv, "timetable", "Church St", "--limit", "1", out=tmp_path / "answer")
    t.shows("Which suburb")
    t.press("bridge", ENTER)
    assert t.ends() == 0 and "Bridge Rd/Church St" in (text := pathlib.Path(tmp_path / "answer").read_text()) and "\x1b" not in text


def test_scripts_are_never_asked(ptv):
    t = Terminal(ptv, "timetable", "Church St", "--json")
    assert t.ends() == 1 and "could be 5 places" in t.text
