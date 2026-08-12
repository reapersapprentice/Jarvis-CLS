"""Email sending skill — sends via SMTP with COMMUNICATIONS tier gating."""
import json
import logging
import smtplib
import time
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any

from app.config import DRAFTS_DIR, Config
from app.constants import RiskTier
from app.skills.base import BaseSkill

logger = logging.getLogger(__name__)


class EmailSendSkill(BaseSkill):
    name = "email_send"
    description = "Send an email via SMTP (requires confirmation)"
    examples = [
        "Send that draft email",
        "Email the report to the team",
        "Send the follow-up now",
    ]
    risk_tier = RiskTier.COMMUNICATIONS
    args_schema = {
        "draft_id": "send a previously saved draft by ID",
        "to": "recipient email(s), comma-separated",
        "cc": "optional CC recipients",
        "subject": "email subject line",
        "body": "email body text",
    }
    category = "communication"
    output_schema = {"required_keys": ["ok", "to", "subject"]}
    async_capable = True

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        # Check SMTP configuration
        host = Config.smtp_host()
        user = Config.smtp_user()
        password = Config.smtp_pass()
        if not host or not user or not password:
            return {"error": "SMTP not configured. Set SMTP_HOST, SMTP_USER, SMTP_PASS env vars."}

        # Load from draft or direct args
        draft_id = (args.get("draft_id") or "").strip()
        if draft_id:
            email_data = self._load_draft(draft_id)
            if "error" in email_data:
                return email_data
        else:
            email_data = {
                "to": (args.get("to") or "").strip(),
                "cc": (args.get("cc") or "").strip(),
                "subject": (args.get("subject") or "").strip(),
                "body": (args.get("body") or "").strip(),
            }

        to = email_data.get("to", "")
        subject = email_data.get("subject", "")
        body = email_data.get("body", "")
        cc = email_data.get("cc", "")

        if not to:
            return {"error": "Missing 'to' field"}
        if not subject:
            return {"error": "Missing 'subject' field"}
        if not body:
            return {"error": "Missing 'body' field"}

        # Build message
        msg = MIMEMultipart()
        msg["From"] = user
        msg["To"] = to
        if cc:
            msg["Cc"] = cc
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain"))

        # Collect all recipients
        recipients = [r.strip() for r in to.split(",")]
        if cc:
            recipients.extend([r.strip() for r in cc.split(",")])

        # Send
        try:
            port = Config.smtp_port()
            with smtplib.SMTP(host, port, timeout=15) as server:
                server.starttls()
                server.login(user, password)
                server.send_message(msg, from_addr=user, to_addrs=recipients)
            logger.info("Email sent to %s: %s", to, subject)

            # Mark draft as sent if applicable
            if draft_id:
                self._mark_draft_sent(draft_id)

            return {"ok": True, "to": to, "subject": subject, "sent_at": time.time()}

        except smtplib.SMTPAuthenticationError:
            return {"error": "SMTP authentication failed. Check credentials."}
        except smtplib.SMTPException as e:
            return {"error": f"SMTP error: {e}"}
        except Exception as e:
            return {"error": f"Failed to send email: {e}"}

    def _load_draft(self, draft_id: str) -> dict[str, Any]:
        path = DRAFTS_DIR / draft_id
        if not path.exists():
            return {"error": f"Draft not found: {draft_id}"}
        try:
            with open(path) as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            return {"error": f"Failed to read draft: {e}"}

    def _mark_draft_sent(self, draft_id: str) -> None:
        path = DRAFTS_DIR / draft_id
        if not path.exists():
            return
        try:
            with open(path) as f:
                data = json.load(f)
            data["status"] = "sent"
            data["sent_at"] = time.time()
            with open(path, "w") as f:
                json.dump(data, f, indent=2)
        except (json.JSONDecodeError, OSError):
            pass
