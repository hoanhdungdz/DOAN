"""Run the application locally without Django's development HTTP server."""
import argparse
import os


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--threads", type=int, default=16)
    args = parser.parse_args()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    os.environ.setdefault("DJANGO_DEBUG", "false")
    os.environ.setdefault("DB_CONN_MAX_AGE", "60")
    from django.core.wsgi import get_wsgi_application
    from common.server import serve_application

    print(f"WSGI API: http://{args.host}:{args.port}, {args.threads} workers", flush=True)
    application = get_wsgi_application()
    from apps.orders.expiry import start_expiry

    stop = start_expiry()
    try:
        serve_application(application, host=args.host, port=args.port, threads=args.threads)
    finally:
        stop.set()
