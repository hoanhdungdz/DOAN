"""Configure Gmail SMTP locally without placing credentials in chat or Git."""

import getpass
import json
import os
from pathlib import Path
import re
import shutil
import smtplib
import ssl
import tempfile

from dotenv import set_key

ROOT = Path(__file__).resolve().parents[1]


def configure_gmail(email, app_password, env_path, progress=None):
    email = email.strip()
    if not re.fullmatch(r"[^\s<>@]+@[^\s<>@]+\.[^\s<>@]+", email):
        raise ValueError("Dia chi email khong hop le.")
    if any(c in email for c in "\r\n\x00"):
        raise ValueError("Dia chi email khong hop le.")
    password = app_password.replace(" ", "").strip()
    if not re.fullmatch(r"[A-Za-z0-9]{16}", password):
        raise ValueError(
            "Can Mat khau ung dung Google gom 16 ky tu; khong dung mat khau dang nhap Gmail."
        )
    env_path = Path(env_path)
    if not env_path.is_file():
        raise ValueError("Khong tim thay be/.env; khong tao de len cau hinh du an.")

    # Authenticate over verified TLS. No mail is sent during configuration.
    for port in (587, 465):
        stage = "connect"

        def report(value):
            nonlocal stage
            stage = value
            if progress:
                progress(port, stage)

        try:
            report("connect")
            connection = (
                smtplib.SMTP("smtp.gmail.com", port, timeout=15)
                if port == 587
                else smtplib.SMTP_SSL(
                    "smtp.gmail.com", port, timeout=15, context=ssl.create_default_context()
                )
            )
            with connection as smtp:
                report("ehlo")
                smtp.ehlo()
                if port == 587:
                    report("starttls")
                    smtp.starttls(context=ssl.create_default_context())
                    smtp.ehlo()
                report("authenticate")
                smtp.login(email, password)
                report("close")
            break
        except (OSError, smtplib.SMTPException) as exc:
            exc.smtp_port = port
            exc.smtp_stage = stage
            # Bad credentials require correction, not another login attempt.
            if isinstance(exc, smtplib.SMTPAuthenticationError) or port == 465:
                raise
            if not isinstance(
                exc, (smtplib.SMTPServerDisconnected, ConnectionError, TimeoutError, OSError)
            ):
                raise

    changes = {
        "EMAIL_DELIVERY_MODE": "smtp",
        "EMAIL_HOST": "smtp.gmail.com",
        "EMAIL_PORT": str(port),
        "EMAIL_USE_TLS": "true" if port == 587 else "false",
        "EMAIL_USE_SSL": "true" if port == 465 else "false",
        "EMAIL_HOST_USER": email,
        "EMAIL_HOST_PASSWORD": password,
        "DEFAULT_FROM_EMAIL": f"Tech Retail <{email}>",
    }
    fd, temporary_name = tempfile.mkstemp(prefix=".env.gmail-", dir=env_path.parent)
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        shutil.copyfile(env_path, temporary)
        for key, value in changes.items():
            set_key(temporary, key, value, quote_mode="always")
        # Preserve all unrelated settings. Replace only after login and every
        # configuration update succeeds, leaving the original intact on error.
        os.replace(temporary, env_path)
    finally:
        temporary.unlink(missing_ok=True)
    return port


def main():
    result_path = ROOT / ".runtime/gmail-setup/result.json"
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result = {"status": "waiting_for_input", "smtp_login_verified": False}
    result_path.write_text(json.dumps(result), encoding="utf-8")
    print("CAU HINH GMAIL CHO TECH RETAIL\n")
    print("1. Bat Xac minh 2 buoc cho tai khoan Google gui mail.")
    print("2. Tao Mat khau ung dung tai: https://myaccount.google.com/apppasswords")
    print("3. Nhap thong tin TAI CUA SO NAY, khong dan mat khau vao chat.")
    print("Dung Mat khau ung dung 16 ky tu, KHONG dung mat khau dang nhap Google.")
    print("Mat khau se khong hien ky tu khi nhap. Kiem tra nay KHONG gui email.\n")
    try:
        email = input("Gmail dung de GUI email: ")
        password = getpass.getpass("Mat khau ung dung (an khi nhap): ")
        print("Dang kiem tra SMTP bao mat; tu thu cong 465 neu 587 bi ngat...")
        port = configure_gmail(
            email,
            password,
            ROOT / "be/.env",
            progress=lambda p, s: print(f"SMTP {p}: {s}", flush=True),
        )
        result = {"status": "configured", "smtp_login_verified": True, "port": port}
        print("\nDA LUU GMAIL SMTP VAO be/.env. Dang nhap SMTP thanh cong.")
        print("Khoi dong lai backend de ap dung. Sau do thu Quen mat khau tren website.")
    except smtplib.SMTPAuthenticationError:
        result["status"] = "authentication_failed"
        print("\nGmail tu choi dang nhap. Kiem tra email va Mat khau ung dung.")
        print("Cau hinh cu duoc giu nguyen. Chay lai script sau khi kiem tra.")
    except ValueError as exc:
        result["status"] = "invalid_input"
        print("\nChua luu cau hinh: " + str(exc))
        print("Tao mat khau tai https://myaccount.google.com/apppasswords roi chay lai.")
    except (OSError, smtplib.SMTPException) as exc:
        result["status"] = "configuration_failed"
        result["error_type"] = type(exc).__name__
        result["stage"] = getattr(exc, "smtp_stage", "validate")
        result["port"] = getattr(exc, "smtp_port", None)
        print("\nChua luu cau hinh. Kiem tra thong tin nhap va ket noi smtp.gmail.com:587/465.")
        print("Loai loi: " + type(exc).__name__)
        print(f"Buoc loi: {result['stage']}; cong: {result['port']}")
        print("Neu ket noi bi ngat: kiem tra VPN/mang roi chay lai script.")
    except KeyboardInterrupt, EOFError:
        result["status"] = "cancelled"
        print("\nDa huy; khong thay doi cau hinh.")
    finally:
        result_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    try:
        input("\nNhan Enter de dong cua so...")
    except KeyboardInterrupt, EOFError:
        pass


if __name__ == "__main__":
    main()
