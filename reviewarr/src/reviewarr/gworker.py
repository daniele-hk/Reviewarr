"""0.9.7.1 The gunicorn worker of Reviewarr: the threaded one, where a slow connection never holds a thread (intake.py).
The Dockerfile starts it with "-k reviewarr.gworker.Worker"."""
import socket

from gunicorn.workers.gthread import ThreadWorker

from . import intake

_PARKED = object()


class Worker(ThreadWorker):
    def init_process(self):
        self.watch = intake.Watch()
        self.room = intake.Room(lambda conn: self.method_queue.defer(self.enqueue_req, conn),
                                lambda conn: self.method_queue.defer(self._drop, conn))
        super().init_process()

    def load_wsgi(self):
        super().load_wsgi()
        self.wsgi = intake.watched(self.wsgi, self.watch)

    def _drop(self, conn):
        self.nr_conns -= 1
        conn.close()

    @staticmethod
    def _before(conn):
        """What gunicorn already read of the next request, behind the one before it."""
        return conn.parser.unreader.buf.getvalue() if conn.parser is not None else b""

    def handle(self, conn):
        got = intake.peek(conn.sock)
        before = self._before(conn)
        if got is None and not before:
            return False
        what = intake.verdict(before + (got or b""))
        if what == intake.WAIT and got is not None:
            return _PARKED
        if what != intake.READY:
            return False
        conn.data_ready = True
        try:   # an ordinary answer fits here whole: a client that reads it slowly holds no thread
            conn.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1024 * 1024)
        except OSError:
            pass
        self.watch.put(conn.sock, intake.WAIT_MAX)
        try:
            return super().handle(conn)
        finally:
            self.watch.drop(conn.sock)

    def finish_request(self, conn, fs):
        try:
            result = False if fs.cancelled() else fs.result()
        except Exception:  # noqa: BLE001  gunicorn already logged it
            result = False
        if result is _PARKED:
            if self.alive:
                return self.room.add(conn.sock, conn, self._before(conn))
        elif result:
            return super().finish_request(conn, fs)   # kept alive for the next request
        self.nr_conns -= 1
        self.room.linger(conn.sock)
