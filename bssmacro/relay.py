"""Lets the macros of several accounts, each on a PC of its own, know of each other.

Every account keeps a card with what the others may need (``team.py``) and gets everyone
else's. They meet at the one account that hosts, on the same network, or at a website of
your own (``site/``). Both take the same question: "here's my card, and I've seen version
n". The answer comes at once if there's something new, else after some seconds, so news
takes no time and little is sent.

Who has the code is in. It's only ever sent to the host or website you typed in.
Standard library only.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger(__name__)

LETTERS = "ABCDEFGHJKMNPQRSTVWXYZ23456789"      # none that look alike
CODE = 12                       # of them: far too many to guess
WAIT = 20.0                     # s an answer may take when there's nothing new
GONE = 60.0                     # s without a word, and an account isn't there any more
MOST_PEOPLE, MOST_BYTES = 12, 20_000
LOOK = 1.0                      # s between looks at our own card
RETRY, LONGEST_RETRY = 2.0, 30.0


# ------------------------------------------------------------------ the code
def new_code() -> str:
    text = "".join(secrets.choice(LETTERS) for _ in range(CODE))
    return "-".join(text[i:i + 4] for i in range(0, CODE, 4))


def plain(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", code.upper())


def room_of(code: str) -> str:
    """Where the accounts with this code meet. It doesn't give the code away."""
    return hashlib.sha256(plain(code).encode()).hexdigest()[:32]


def own_ip() -> str:
    """This PC's address on the Wi-Fi. Nothing is sent: it only asks which way out it'd take."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return "localhost"


# ------------------------------------------------------------------ the host
class Refused(Exception):
    def __init__(self, status: int):
        super().__init__(status)
        self.status = status


class Room:
    """The cards of everyone who's there. ``site/src/index.js`` does the same."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.people: dict[str, dict] = {}
        self.version = time.time_ns() // 1_000_000     # not one seen before the macro restarted
        self.news = threading.Condition()

    def _sweep(self) -> None:
        for who in [k for k, p in self.people.items() if self.clock() - p["at"] > GONE]:
            del self.people[who]
            self._changed()

    def _changed(self) -> None:
        self.version += 1
        self.news.notify_all()

    def visit(self, ask: dict) -> dict:
        """Take someone's card, and answer with everyone else's."""
        who, name, n = str(ask["id"])[:64], str(ask["name"])[:40], int(ask["n"])
        with self.news:
            self._sweep()
            if ask.get("leave"):
                if self.people.pop(who, None):
                    self._changed()
                return {"version": self.version, "people": []}
            if any(k != who and p["name"].casefold() == name.casefold()
                   for k, p in self.people.items()):
                raise Refused(409)
            old = self.people.get(who)
            if old is None and len(self.people) >= MOST_PEOPLE:
                raise Refused(429)
            if old is None or n >= old["n"]:        # else it was overtaken on its way
                new = {"name": name, "card": ask["card"], "n": n, "now": float(ask["now"]),
                       "at": self.clock()}
                self.people[who] = new
                if old is None or (old["name"], old["card"]) != (name, new["card"]):
                    self._changed()
            until = self.clock() + min(WAIT, max(0.0, float(ask.get("wait", 0))))
            while self.version == ask.get("seen") and (left := until - self.clock()) > 0:
                self.news.wait(left)
            self._sweep()
            return {"version": self.version, "people": [
                {"name": p["name"], "card": p["card"], "now": p["now"], "age": self.clock() - p["at"]}
                for k, p in self.people.items() if k != who]}


class Host:
    """The room on this PC, for the accounts on the same network."""

    def __init__(self, code: str, port: int):
        self.room = Room()
        secret, path, room = plain(code), f"/api/relay/{room_of(code)}", self.room

        class Handler(BaseHTTPRequestHandler):
            timeout = 30

            def log_message(self, *args):   # keep the macro log clean
                pass

            def do_POST(self):
                try:
                    given = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
                    if self.path != path or not secrets.compare_digest(
                            given.encode(), secret.encode()):
                        raise Refused(403)
                    size = int(self.headers.get("Content-Length") or 0)
                    if not 0 < size <= MOST_BYTES:
                        raise Refused(413)
                    status, answer = 200, room.visit(json.loads(self.rfile.read(size)))
                except Refused as no:
                    status, answer = no.status, {}
                except (ValueError, KeyError, TypeError, AttributeError):
                    status, answer = 400, {}
                body = json.dumps(answer).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:             # they've gone meanwhile
                    pass

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            # On Windows this would let two of them have the same port. Elsewhere the port
            # stays shut for a minute after we close without it.
            allow_reuse_address = sys.platform != "win32"

            def handle_error(self, request, client_address):
                log.debug("Relay: a question broke off", exc_info=True)

        self.server = Server(("0.0.0.0", port), Handler)
        threading.Thread(target=self.server.serve_forever, name="relay host", daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        with self.room.news:            # who still waits for an answer gets one, and asks anew
            self.room._changed()


# ------------------------------------------------------------------ everyone
@dataclass(frozen=True)
class Person:
    """Another account. ``ahead``: by how much its clock is ahead of ours."""

    name: str
    card: dict
    ahead: float = 0.0

    def ago(self, at) -> float:
        """How long ago something on its card was, by its own clock."""
        return time.time() + self.ahead - at if isinstance(at, (int, float)) else float("inf")


def base_of(settings) -> str:
    """Where this account asks. ValueError says what's missing."""
    if settings.mode == "host":
        return f"http://127.0.0.1:{settings.port}"
    if settings.mode == "join":
        where = settings.address.strip().removeprefix("http://").rstrip("/")
        if not re.fullmatch(r"[\w.\-]+(:\d+)?", where):
            raise ValueError("Type in the address that the hosting account shows.")
        return f"http://{where if ':' in where else f'{where}:{settings.port}'}"
    where = settings.site.strip().rstrip("/")
    if not re.match(r"https://|http://(localhost|127\.0\.0\.1)[:/]", where + "/"):
        raise ValueError("Type in the address of your website. It starts with https://.")
    return where


class Relay:
    """This account's line to the others, for as long as the macro is open."""

    _shared: Relay | None = None

    def __init__(self, settings, card: Callable[[], dict]):
        self.settings, self.card = replace(settings), card
        self.id = secrets.token_hex(8)
        self.host: Host | None = None
        self.problem = ""               # why we aren't connected, for the window
        self.heard = float("-inf")      # when we last got an answer (monotonic)
        self._people: list[Person] = []
        self._version = -1
        self._n = 0
        self._sent: dict | None = None
        self._lock = threading.Lock()
        self._closed = threading.Event()

    @classmethod
    def for_settings(cls, settings, card: Callable[[], dict]) -> Relay | None:
        """The one line for these settings, opened if needed (None while it's off)."""
        old = cls._shared
        if old is not None and old.settings == settings:
            old.card = card
            return old
        cls._shared = None
        if old is not None:
            old.close()
        if settings.mode != "off":
            cls._shared = cls(settings, card)
            cls._shared.open()
        return cls._shared

    def open(self) -> None:
        s = self.settings
        try:
            if not s.name.strip():
                raise ValueError("Give this account a name.")
            if len(plain(s.code)) != CODE:
                raise ValueError(f"The code has {CODE} letters and numbers.")
            self.base = base_of(s)
            if s.mode == "host":
                self.host = Host(s.code, s.port)
        except ValueError as exc:
            self.problem = str(exc)
            return
        except OSError as exc:
            log.warning("Couldn't host on port %s: %s", s.port, exc)
            self.problem = f"Port {s.port} is taken. Is another account already hosting on this PC?"
            return
        # A proxy of the PC's knows nothing of the machines beside it.
        self._open = (urllib.request.build_opener(urllib.request.ProxyHandler({}))
                      if s.mode != "website" else urllib.request.build_opener()).open
        for do, name in ((self._listen, "relay"), (self._tell, "relay card")):
            threading.Thread(target=do, name=name, daemon=True).start()

    def close(self) -> None:
        if self._closed.is_set():
            return
        self._closed.set()
        if self.host is not None:           # at once: the next one may want the same port
            self.host.close()
            return

        def leave() -> None:                # without holding up the window
            try:
                if self.connected:
                    self._ask(leave=True)
            except (OSError, ValueError):
                pass

        threading.Thread(target=leave, daemon=True).start()

    # ------------------------------------------------------------- asking
    @property
    def connected(self) -> bool:
        return time.monotonic() - self.heard < GONE

    def people(self) -> list[Person]:
        """The others, by name."""
        return self._people if self.connected else []

    def _ask(self, wait: float = 0.0, leave: bool = False) -> dict:
        with self._lock:
            self._n += 1
            card = self.card()
            ask = {"id": self.id, "name": self.settings.name.strip(), "n": self._n, "card": card,
                   "now": time.time(), "seen": self._version if wait else None, "wait": wait,
                   "leave": leave}
        request = urllib.request.Request(
            f"{self.base}/api/relay/{room_of(self.settings.code)}", data=json.dumps(ask).encode(),
            method="POST", headers={"Authorization": f"Bearer {plain(self.settings.code)}",
                                    "Content-Type": "application/json",
                                    "User-Agent": "HoneywiseMacro"})
        with self._open(request, timeout=wait + 15) as response:
            answer = json.loads(response.read(2_000_000))
        self._sent = card
        return answer

    def _listen(self) -> None:
        """Hear what's new, for as long as we're open."""
        pause = RETRY
        while not self._closed.is_set():
            try:
                began = time.monotonic()
                answer = self._ask(WAIT if self.connected and not self.problem else 0.0)
                self._take(answer)
                if self.problem:
                    log.info("Connected to your other accounts again.")
                self.problem, pause = "", RETRY
                # Should an answer without news ever come at once, don't ask in a circle.
                if time.monotonic() - began < 0.2 and self._closed.wait(0.2):
                    return
            except Exception as exc:  # noqa: BLE001 - it must never get in the macro's way
                why = self._in_words(exc)
                if why != self.problem and not self._closed.is_set():
                    log.warning("Not connected to your other accounts: %s", why)
                self.problem = why
                self._closed.wait(pause)
                pause = min(LONGEST_RETRY, pause * 2)

    def _take(self, answer: dict) -> None:
        now = time.time()
        found = [Person(str(p["name"]), p["card"] if isinstance(p["card"], dict) else {},
                        float(p["now"]) + float(p["age"]) - now) for p in answer["people"]]
        before = {p.name for p in self._people} if self.connected else set()
        self._people = sorted(found, key=lambda p: p.name.casefold())
        self._version, self.heard = answer["version"], time.monotonic()
        names = {p.name for p in found}
        for name in sorted(names - before):
            log.info("%s is connected.", name)
        for name in sorted(before - names):
            log.info("%s isn't connected any more.", name)

    def _tell(self) -> None:
        """Send our card as soon as it changes; the other thread's question may just wait."""
        while not self._closed.wait(LOOK):
            try:
                if self.connected and not self.problem and self.card() != self._sent:
                    self._ask()
            except Exception as exc:  # noqa: BLE001 - the other thread says so and tries again
                log.debug("Couldn't send the card: %s", exc)

    def _in_words(self, exc: Exception) -> str:
        if isinstance(exc, urllib.error.HTTPError):
            return {403: "The code isn't the one of the hosting account.",
                    404: "That website doesn't know this yet. Put the newest version of it online.",
                    409: f"Another account is called “{self.settings.name.strip()}” already.",
                    429: f"There are {MOST_PEOPLE} accounts already."}.get(
                        exc.code, f"The other side answered with error {exc.code}.")
        if isinstance(exc, OSError):
            return (f"Can't reach {self.base.split('//')[1]}. " + (
                "Is the macro open on the hosting account, and allowed through its firewall?"
                if self.settings.mode == "join" else "It keeps trying."))
        return f"That went wrong: {exc}"
