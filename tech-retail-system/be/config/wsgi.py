import os
import sys
from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
application = get_wsgi_application()

# Django loads this module in the serving process, not its autoreloader parent.
# External multi-process WSGI deployments use the scheduled management command.
if sys.argv[1:2] == ["runserver"]:
    from apps.orders.expiry import start_expiry

    start_expiry()
