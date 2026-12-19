"""Sending report e-mails. Two ways, chosen by environment variables:

  CLOUDPOS_RESEND_API_KEY + CLOUDPOS_MAIL_FROM            (Resend, an e-mail service)
  CLOUDPOS_SMTP_HOST, _PORT, _USER, _PASS + CLOUDPOS_MAIL_FROM   (any SMTP, e.g. Gmail app password)

With neither set, nothing is sent and the report is logged as 'not_set_up' so the dashboard says so.
"""
from __future__ import annotations

import base64
import os
import smtplib
import threading
import time
from email.message import EmailMessage

import httpx

from . import models as m
from .database import SessionLocal


def configured() -> str:
    if os.environ.get("CLOUDPOS_RESEND_API_KEY"):
        return "resend"
    if os.environ.get("CLOUDPOS_SMTP_HOST"):
        return "smtp"
    return ""


def mail_from(display: str = "") -> str:
    addr = (os.environ.get("CLOUDPOS_MAIL_FROM") or os.environ.get("CLOUDPOS_SMTP_USER")
            or ("onboarding@resend.dev" if configured() == "resend" else "reports@localhost"))
    display = "".join(ch for ch in display if ch.isalnum() or ch in " -_.&")[:60].strip()
    return f"{display} <{addr}>" if display and "<" not in addr else addr


def transport(to: list[str], subject: str, text: str, html: str, attach_name: str, attach_text: str, sender: str) -> None:
    """Raises on failure."""
    mode = configured()
    if mode == "resend":
        r = httpx.post("https://api.resend.com/emails", timeout=20,
                       headers={"Authorization": "Bearer " + os.environ["CLOUDPOS_RESEND_API_KEY"]},
                       json={"from": sender, "to": to, "subject": subject, "text": text, "html": html,
                             "attachments": [{"filename": attach_name, "content": base64.b64encode(attach_text.encode()).decode()}]})
        if r.status_code >= 300:
            raise RuntimeError(f"Resend {r.status_code}: {r.text[:200]}")
        return
    if mode == "smtp":
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = sender, ", ".join(to), subject
        msg.set_content(text)
        msg.add_alternative(html, subtype="html")
        msg.add_attachment(attach_text.encode(), maintype="text", subtype="plain", filename=attach_name)
        host, port = os.environ["CLOUDPOS_SMTP_HOST"], int(os.environ.get("CLOUDPOS_SMTP_PORT") or 587)
        cls = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
        with cls(host, port, timeout=20) as s:
            if port != 465:
                s.starttls()
            if os.environ.get("CLOUDPOS_SMTP_USER"):
                s.login(os.environ["CLOUDPOS_SMTP_USER"], os.environ.get("CLOUDPOS_SMTP_PASS", ""))
            s.send_message(msg)
        return
    raise RuntimeError("E-mail sending is not set up on the server")


def deliver(log_id: int, to: list[str], subject: str, text: str, html: str, attach_name: str, attach_text: str,
            sender: str, tries: int = 3, wait: float = 20.0) -> str:
    """Try to send; record the outcome on the EmailLog row. Returns the final status."""
    status, error = "failed", ""
    if not configured():
        status, error, tries = "not_set_up", "E-mail sending is not set up on the server", 0
    for attempt in range(1, tries + 1):
        try:
            transport(to, subject, text, html, attach_name, attach_text, sender)
            status, error = "sent", ""
            break
        except Exception as e:  # noqa: BLE001 - any failure is recorded, never raised into a sale
            error = str(e)[:300]
            if attempt < tries:
                time.sleep(wait * attempt)
    with SessionLocal() as db:
        row = db.get(m.EmailLog, log_id)
        if row:
            row.status, row.error, row.attempts = status, error, row.attempts + max(tries, 1)
            db.commit()
    return status


def deliver_in_background(*args, **kw) -> None:
    threading.Thread(target=deliver, args=args, kwargs=kw, daemon=True).start()
