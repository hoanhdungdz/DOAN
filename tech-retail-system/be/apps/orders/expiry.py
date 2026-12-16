"""Periodic reservation cleanup for the project's single-process servers."""

import logging
from threading import Event, Thread

from django.db import connections

from .services import expire_orders

logger = logging.getLogger(__name__)


def run_expiry(stop):
    # Each pass owns its database connections. Never overlap two passes.
    while not stop.wait(60):
        try:
            count = expire_orders()
            if count:
                logger.info("Released expired orders: %d", count)
        except Exception:
            logger.exception("Reservation cleanup failed, retrying in one minute")
        finally:
            connections.close_all()


def start_expiry():
    stop = Event()
    Thread(target=run_expiry, args=(stop,), name="order-expiry", daemon=True).start()
    return stop
