"""0.9.7.1 Slow clients: no thread is given to a request that has not arrived yet.

gunicorn runs 12 threads and by itself lets a connection hold one from its first byte, for as long as it likes: a dozen
connections that send one byte and then nothing stopped Reviewarr for everybody, without signing in. Here (used by
gworker.py, the worker of the Dockerfile, which holds what depends on gunicorn):
- Room: a connection waits outside the threads until its headers are in, with its body when that is small (every
  request but uploads). After WAIT_MAX seconds it is closed; when the room is full the oldest leaves.
- Watch: what still has to happen inside a thread (a large body coming in, the answer going out) has a time limit that
  grows with its size, at RATE bytes a second. When it is over the connection is cut, and the thread is free again.
- big_body(): how many large bodies are received at once, for everybody and for one person (app.py).
Plain sockets only, so the tests run everywhere."""
import contextlib
import re
import selectors
import socket
import threading
import time

HEAD_MAX = 64 * 1024     # headers longer than this are refused
WHOLE = 32 * 1024        # a body up to this size is waited for outside the threads
WAIT_MAX = 15            # seconds to send the headers (and a small body)
ROOM_MAX = 500           # connections waiting at once
LINGER = 2               # seconds left to the other side to read the end of an answer before the connection is closed
RATE = 16 * 1024         # bytes a second: the slowest connection that is still served
BASE = 20                # seconds given to any size
READY, WAIT, DROP = "ready", "wait", "drop"
_LENGTH = re.compile(rb"(?i)\r\ncontent-length:[ \t]*(\d{1,12})[ \t]*(?=\r\n)")


def verdict(buf):
    """What to do with a connection that has sent buf so far."""
    end = buf.find(b"\r\n\r\n")
    if end < 0:
        return DROP if len(buf) >= HEAD_MAX else WAIT
    m = _LENGTH.search(buf, 0, end + 2)
    size = int(m.group(1)) if m else 0
    return WAIT if size <= WHOLE and len(buf) < end + 4 + size else READY


def peek(sock):
    """What has arrived and is still unread, left where it is; None when the other side has gone."""
    sock.setblocking(False)
    try:
        return sock.recv(HEAD_MAX + WHOLE, socket.MSG_PEEK) or None
    except (BlockingIOError, InterruptedError):
        return b""
    except OSError:
        return None


def _shut(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class Watch:
    """Cuts the connections that take longer than they were given. One thread for all of them."""

    def __init__(self, every=1.0):
        self._until, self._lock, self._every, self._on = {}, threading.Lock(), every, False

    def put(self, sock, seconds):
        if sock is None:
            return
        with self._lock:
            self._until[sock] = time.monotonic() + seconds
            if not self._on:
                self._on = True
                threading.Thread(target=self._run, daemon=True, name="slow-connections").start()

    def drop(self, sock):
        with self._lock:
            self._until.pop(sock, None)

    def _run(self):
        while True:
            time.sleep(self._every)
            t = time.monotonic()
            with self._lock:   # cut under the lock: a connection given back a moment before is never touched
                for sock in [s for s, until in self._until.items() if until < t]:
                    del self._until[sock]
                    _shut(sock)


class Room:
    """Where connections wait, watched by one thread. ready(item) is called from it when a request has arrived,
    gone(item) when the connection is to be closed (nothing came in time, or the other side left)."""

    def __init__(self, ready, gone):
        self._ready, self._gone = ready, gone
        self._new, self._lock = [], threading.Lock()
        self._sel = selectors.DefaultSelector()
        self._wake_r, self._wake_w = socket.socketpair()
        self._wake_r.setblocking(False)
        self._wake_w.setblocking(False)
        self._sel.register(self._wake_r, selectors.EVENT_READ, None)
        self._in = {}   # sock -> [item, before, until, look again at (0 = when something arrives), pause, closing]
        threading.Thread(target=self._run, daemon=True, name="waiting-room").start()

    def add(self, sock, item, before=b""):
        """before: bytes of this request already taken from the socket."""
        self._push([sock, item, before, time.monotonic() + WAIT_MAX, False])

    def linger(self, sock):
        """Closes a connection once the other side has read the answer, without holding a thread meanwhile."""
        try:
            sock.shutdown(socket.SHUT_WR)
            self._push([sock, None, b"", time.monotonic() + LINGER, True])
        except OSError:
            sock.close()

    def _push(self, row):
        with self._lock:
            self._new.append(row)
        try:
            self._wake_w.send(b"x")
        except OSError:   # already full of wake-ups: it is awake
            pass

    def _leave(self, sock):
        self._in.pop(sock, None)
        with contextlib.suppress(KeyError, ValueError, OSError):
            self._sel.unregister(sock)

    def _out(self, sock, how):
        row = self._in.get(sock)
        self._leave(sock)
        if row[5]:
            sock.close()
        elif how == READY:
            self._ready(row[0])
        else:
            self._gone(row[0])

    def _look(self, sock):
        row = self._in[sock]
        if row[5]:   # closing: throw away what still comes
            try:
                data = sock.recv(65536)
            except (BlockingIOError, InterruptedError):
                return
            except OSError:
                data = b""
            if not data:
                self._out(sock, DROP)
            return
        got = peek(sock)
        what = DROP if got is None else verdict(row[1] + got)
        if what != WAIT:
            self._out(sock, what)
        elif got:   # a part is there: the socket stays "readable", so it is looked at again after a pause
            with contextlib.suppress(KeyError, ValueError, OSError):
                self._sel.unregister(sock)
            row[4] = min(.5, row[4] * 2)
            row[3] = time.monotonic() + row[4]

    def _step(self):
        t = time.monotonic()
        nearest = min((min(r[2], r[3] or r[2]) for r in self._in.values()), default=t + 5)
        for key, _ in self._sel.select(max(0, min(5, nearest - t))):
            if key.fileobj is self._wake_r:
                with contextlib.suppress(OSError):
                    self._wake_r.recv(4096)
            elif key.fileobj in self._in:
                self._look(key.fileobj)
        with self._lock:
            new, self._new = self._new, []
        for sock, item, before, until, closing in new:
            while len(self._in) >= ROOM_MAX:
                self._out(next(iter(self._in)), DROP)
            self._in[sock] = [item, before, until, 0, .02, closing]
            try:
                sock.setblocking(False)
                self._sel.register(sock, selectors.EVENT_READ, None)
            except (OSError, ValueError, KeyError):
                self._out(sock, DROP)
        t = time.monotonic()
        for sock, row in list(self._in.items()):
            if row[2] <= t:
                self._out(sock, DROP)
            elif row[3] and row[3] <= t:
                self._look(sock)

    def _run(self):
        while True:
            try:
                self._step()
            except Exception:  # noqa: BLE001  one odd connection must not stop the others
                time.sleep(.05)


def seconds_for(size):
    return BASE + max(0, size) / RATE


def _number(v):
    return int(v) if str(v or "").isdigit() and len(str(v)) < 13 else 0


def watched(app, watch):
    """The WSGI app with a time limit on what it receives and on what it sends (never on the work in between).
    environ["reviewarr.body_in"]() says that the whole body has been read."""
    def wsgi(environ, start_response):
        sock, sent = environ.get("gunicorn.socket"), [0]
        size = _number(environ.get("CONTENT_LENGTH"))
        if size:
            watch.put(sock, seconds_for(size))
        elif environ.get("HTTP_TRANSFER_ENCODING"):
            watch.put(sock, 3 * BASE)
        else:
            watch.drop(sock)
        environ["reviewarr.body_in"] = lambda: watch.drop(sock)

        def started(status, headers, exc_info=None):
            sent[0] = next((_number(v) for k, v in headers if k.lower() == "content-length"), 0)
            return start_response(status, headers, exc_info)
        out = app(environ, started)
        watch.put(sock, seconds_for(sent[0]))
        return out
    return wsgi


# ---------------------------------------------------------------- large bodies
BIG_MAX, BIG_EACH = 5, 3   # uploads and long texts received at the same time: in all, and from one person
_big, _big_lock = {}, threading.Lock()


class Full(Exception):
    """Too many large bodies are coming in already."""


@contextlib.contextmanager
def big_body(who):
    with _big_lock:
        if sum(_big.values()) >= BIG_MAX or _big.get(who, 0) >= BIG_EACH:
            raise Full()
        _big[who] = _big.get(who, 0) + 1
    try:
        yield
    finally:
        with _big_lock:
            _big[who] -= 1
            if not _big[who]:
                del _big[who]
