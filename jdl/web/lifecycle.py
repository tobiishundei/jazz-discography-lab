"""Process-local HTTP admission and graceful exit for the local JDL server."""
import signal
from threading import Lock


class RequestLifecycle:
    """Admission and shutdown share one lock; hold it only for counters.

    A request remains active through WSGI iteration and cleanup, not merely
    until the view returns. No research data or client identity is kept here.
    """
    def __init__(self):
        self._lock = Lock()
        self._active = 0
        self._closing = False

    def _admit(self):
        with self._lock:
            if self._closing:
                return False
            self._active += 1
            return True

    def _release(self):
        with self._lock:
            self._active -= 1

    def request_exit(self):
        """Only call from an admitted, authenticated exit POST."""
        with self._lock:
            if self._closing or self._active != 1:
                return False
            self._closing = True
            return True

    def drain(self):
        """For an OS stop request: reject new work and retain admitted work."""
        with self._lock:
            self._closing = True

    @property
    def drained(self):
        with self._lock:
            return self._closing and self._active == 0

    def wrap(self, application):
        def dispatch(environ, start_response):
            if not self._admit():
                body = b'JDL is shutting down. No new request was accepted.'
                start_response('503 Service Unavailable', [
                    ('Content-Type', 'text/plain; charset=utf-8'),
                    ('Content-Length', str(len(body))),
                    ('Cache-Control', 'no-store'),
                    ('X-Content-Type-Options', 'nosniff'),
                    ('Content-Security-Policy', "default-src 'none'; frame-ancestors 'none'"),
                    ('Referrer-Policy', 'no-referrer'),
                ])
                yield body
                return
            response = None
            try:
                response = application(environ, start_response)
                for chunk in response:
                    yield chunk
            finally:
                try:
                    if response is not None and hasattr(response, 'close'):
                        response.close()
                finally:
                    self._release()
        return dispatch


def serve_local(app, port, lifecycle):
    """Serve in the main thread; finish accepted work and join HTTP handlers.

    A Python signal handler never takes the admission lock or calls shutdown.
    A short accept timeout lets the main loop observe the signal promptly.
    Socket idle timeouts bound incomplete network I/O, not research computation.
    """
    from werkzeug.serving import make_server, WSGIRequestHandler

    class LocalHandler(WSGIRequestHandler):
        timeout = 30

    requested = False

    def request_drain(signum, frame):
        nonlocal requested
        requested = True

    previous = {}
    server = None
    try:
        for sig in (signal.SIGTERM, signal.SIGINT):
            previous[sig] = signal.signal(sig, request_drain)
        server = make_server('127.0.0.1', port, app, threaded=True,
                             request_handler=LocalHandler)
        # Do not abandon a worker between WSGI completion and the last socket
        # write. ThreadingMixIn.server_close joins non-daemon request threads.
        server.daemon_threads = False
        server.block_on_close = True
        server.timeout = 0.2
        server.log_startup()
        while True:
            if requested:
                lifecycle.drain()
            if lifecycle.drained:
                break
            server.handle_request()
    finally:
        try:
            if server is not None:
                lifecycle.drain()
                server.server_close()
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)
    print('JDL server stopped.', flush=True)
