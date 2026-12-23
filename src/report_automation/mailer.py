"""Sends/drafts the report through the desktop Outlook app (Windows COM), so it goes out from your own account."""

import json
import os
import time
from datetime import datetime
from email.message import EmailMessage
from report_automation.paths import CONFIG_DIR, DATA_DIR


def load_mail_config():
    config = json.loads((CONFIG_DIR / "email.json").read_text("utf-8"))
    for key in ("to", "cc"):
        config[key] = [a for a in config.get(key, []) if a]
    return config


SENT_LOG = DATA_DIR / "history" / "data_streaming_sent.json"


class AlreadySent(RuntimeError):
    pass


def sent_info(day):
    """Record {sent_at, to, subject} if the report for `day` was already emailed, else None."""
    log = json.loads(SENT_LOG.read_text("utf-8")) if SENT_LOG.exists() else {}
    return log.get(day.isoformat())


def record_sent(day, config, subject):
    log = json.loads(SENT_LOG.read_text("utf-8")) if SENT_LOG.exists() else {}
    log[day.isoformat()] = {"sent_at": datetime.now().isoformat(timespec="seconds"),
                            "to": config["to"], "subject": subject}
    SENT_LOG.parent.mkdir(parents=True, exist_ok=True)
    SENT_LOG.write_text(json.dumps(dict(sorted(log.items())), indent=2), "utf-8")


def send_report_once(config, subject, html_body, day, force=False):
    """Sends the report for `day` unless it was already sent; raises AlreadySent. Logs only after a successful send."""
    previous = sent_info(day)
    if previous and not force:
        raise AlreadySent(f"Report for {day} was already emailed at {previous['sent_at']} (use --force to resend).")
    send_html(config, subject, html_body)
    record_sent(day, config, subject)


def _joined(addresses):
    return "; ".join(addresses)


def _outlook():
    """Connects to desktop Outlook, launching it first if it isn't running."""
    import pythoncom
    import win32com.client

    try:
        return win32com.client.Dispatch("Outlook.Application")
    except pythoncom.com_error:
        os.startfile("outlook.exe")
        for _ in range(12):
            time.sleep(5)
            try:
                return win32com.client.Dispatch("Outlook.Application")
            except pythoncom.com_error:
                continue
        raise RuntimeError("Could not connect to Outlook; open Outlook manually and retry.")


def write_eml(config, subject, html_body, path):
    """Unsent .eml draft (X-Unsent) that Outlook opens in compose mode."""
    message = EmailMessage()
    message["X-Unsent"] = "1"
    if config.get("from"):
        message["From"] = config["from"]
    message["To"] = _joined(config["to"]).replace(";", ",")
    if config["cc"]:
        message["Cc"] = _joined(config["cc"]).replace(";", ",")
    message["Subject"] = subject
    message.set_content("This report needs an HTML-capable mail client.")
    message.add_alternative(html_body, subtype="html")
    path.write_bytes(bytes(message))
    return path


def send_html(config, subject, html_body, send=True):
    """Sends via Outlook; with send=False the message is left open as a draft for review."""
    if not config["to"]:
        raise RuntimeError("config/email.json has no 'to' recipients.")
    outlook = _outlook()
    mail = outlook.CreateItem(0)
    mail.To = _joined(config["to"])
    mail.CC = _joined(config["cc"])
    mail.Subject = subject
    mail.HTMLBody = html_body
    sender = (config.get("from") or "").lower()
    if sender:
        for account in outlook.Session.Accounts:
            if account.SmtpAddress.lower() == sender:
                mail.SendUsingAccount = account
                break
        else:
            raise RuntimeError(f"No Outlook account for '{sender}' is signed in on this machine.")
    if send:
        mail.Send()
    else:
        mail.Display()
