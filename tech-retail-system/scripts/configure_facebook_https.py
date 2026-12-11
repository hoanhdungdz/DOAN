"""Configure an existing HTTPS dev tunnel without displaying any credentials."""

import argparse
from pathlib import Path
import sys

from dotenv import dotenv_values, set_key

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "be"))
from common.dev_tunnel import LOCAL_HTTPS_ORIGINS, validate_origin  # noqa: E402

CALLBACK_PATH = "/api/v1/auth/facebook/callback/"


def configure(root, origin):
    backend = root / "be" / ".env"
    frontend = root / "fe" / ".env.local"
    values = dotenv_values(backend)
    validate_origin(origin, values.get("APP_ENV", "development"))
    if values.get("APP_ENV", "development") != "development":
        raise ValueError("This helper only configures development environments.")
    if not backend.is_file():
        raise ValueError("Configure be/.env before using this helper.")
    if origin in LOCAL_HTTPS_ORIGINS:
        for name in ("localhost.pem", "localhost-key.pem"):
            if not (root / ".runtime" / "local-https" / name).is_file():
                raise ValueError("Create the mkcert certificate/key in .runtime/local-https first.")
    previous = values.get("DEV_PUBLIC_ORIGIN", "")
    callbacks = [
        uri.strip()
        for uri in (
            values.get("FACEBOOK_REDIRECT_URIS") or values.get("FACEBOOK_REDIRECT_URI") or ""
        ).split(",")
        if uri.strip() and uri.strip() != previous + CALLBACK_PATH
    ]
    if origin and origin + CALLBACK_PATH not in callbacks:
        callbacks.append(origin + CALLBACK_PATH)
    originals = {path: path.read_bytes() if path.exists() else None for path in (backend, frontend)}
    try:
        set_key(backend, "DEV_PUBLIC_ORIGIN", origin)
        set_key(backend, "FACEBOOK_REDIRECT_URIS", ",".join(callbacks))
        set_key(frontend, "DEV_PUBLIC_ORIGIN", origin)
    except Exception:
        for path, contents in originals.items():
            if contents is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(contents)
        raise
    return origin + CALLBACK_PATH if origin else ""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--origin", help="Existing HTTPS tunnel origin, without a trailing slash")
    group.add_argument(
        "--disable", action="store_true", help="Remove the managed tunnel configuration"
    )
    args = parser.parse_args()
    callback = configure(ROOT, "" if args.disable else args.origin)
    if callback:
        print("Configured HTTPS callback:", callback)
        print(
            "Register this exact URI in Meta > Facebook Login > Settings > Valid OAuth Redirect URIs."
        )
        print("Open:", args.origin + "/login")
    else:
        print("Development tunnel configuration disabled; other callbacks preserved.")
    print("Restart the backend to reload .env, including the autoreloader parent process.")
    print("Vite normally reloads fe/.env.local automatically; restart it if needed.")


if __name__ == "__main__":
    main()
