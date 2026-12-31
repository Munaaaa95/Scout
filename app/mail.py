"""Scout's own emails (sign-up and password codes), sent through any SMTP service set in .env.

This has nothing to do with the Gmail people connect: job emails never go through here.
"""

import os
import smtplib
import ssl
from email.message import EmailMessage


class MailError(RuntimeError):
    pass


def on() -> bool:
    return bool(os.getenv("SCOUT_SMTP_HOST", "").strip())


def send(to: str, subject: str, body: str) -> None:
    """Raises MailError with a reason fit to show."""
    if not on():
        raise MailError("Scout's email isn't set up. Add the SCOUT_SMTP settings to .env and restart Scout.")
    host, port = os.environ["SCOUT_SMTP_HOST"].strip(), int(os.getenv("SCOUT_SMTP_PORT") or 587)
    user, password = os.getenv("SCOUT_SMTP_USER", "").strip(), os.getenv("SCOUT_SMTP_PASSWORD", "")
    msg = EmailMessage()
    msg["From"] = os.getenv("SCOUT_SMTP_FROM", "").strip() or f"Scout <{user}>"
    msg["To"], msg["Subject"] = to, subject
    msg.set_content(body)
    tls = ssl.create_default_context()
    try:
        with (smtplib.SMTP_SSL(host, port, timeout=20, context=tls) if port == 465 else smtplib.SMTP(host, port, timeout=20)) as server:
            if port != 465:
                server.starttls(context=tls)  # never send a password or code unencrypted
            if user:
                server.login(user, password)
            server.send_message(msg)
    except smtplib.SMTPAuthenticationError as exc:
        raise MailError("The mail service refused Scout's user name or password. Check SCOUT_SMTP_USER and SCOUT_SMTP_PASSWORD.") from exc
    except (OSError, smtplib.SMTPException) as exc:
        raise MailError(f"Scout couldn't send that email ({type(exc).__name__}). Try again in a minute.") from exc
