"""Bounded WSGI worker pool and an OS backlog sized for local bursts."""
import logging
import sys


def serve_application(application, *, host="127.0.0.1", port=8000, threads=16,
                      simulate_client_ips=False):
    from waitress.server import create_server

    if not 1 <= threads <= 64:
        raise ValueError("Use 1–64 WSGI workers, leaving headroom for MySQL connections.")
    options = {
        "host": host, "port": port, "threads": threads,
        "backlog": 4096,
        # Windows select() has a limited FD set. Additional TCP connections
        # wait in the OS backlog rather than spawning unbounded DB workers.
        "connection_limit": 256,
        "channel_timeout": 120,
        "cleanup_interval": 1,
        "expose_tracebacks": False,
    }
    if simulate_client_ips:
        # Used only by the disposable, loopback-only JMeter fixture. The normal
        # application does not trust arbitrary request-supplied proxy headers.
        if host != "127.0.0.1":
            raise ValueError("Simulated client IPs require loopback binding.")
        options.update(trusted_proxy="127.0.0.1", trusted_proxy_count=1,
                       trusted_proxy_headers={"x-forwarded-for"})
    logging.getLogger("waitress.queue").setLevel(logging.ERROR)
    # Winsock must receive the hint on the first listen(), not a later
    # reconfiguration of a socket already listening with a capped queue.
    server = create_server(application, _start=sys.platform != "win32", **options)
    try:
        if sys.platform == "win32":
            # A plain positive backlog can be silently capped by Winsock.
            # SOMAXCONN_HINT(4096) is -4096; Python's socket.listen clamps
            # negatives, so request this documented Windows hint directly.
            import ctypes
            winsock = ctypes.WinDLL("Ws2_32.dll")
            winsock.listen.argtypes = [ctypes.c_size_t, ctypes.c_int]
            winsock.listen.restype = ctypes.c_int
            winsock.WSAGetLastError.restype = ctypes.c_int
            if winsock.listen(server.socket.fileno(), -4096) != 0:
                raise OSError(winsock.WSAGetLastError(), "Cannot configure Windows accept queue")
            server.accepting = True
        server.run()
    finally:
        server.close()
