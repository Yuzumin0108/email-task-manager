import os
import base64
import json
from datetime import datetime
from typing import Optional
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from dotenv import load_dotenv

load_dotenv()

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/calendar",
]

CREDENTIALS_PATH = os.getenv("GOOGLE_CREDENTIALS_PATH", "credentials/credentials.json")
TOKEN_PATH = os.getenv("GOOGLE_TOKEN_PATH", "credentials/token.json")


def get_google_credentials() -> Credentials:
    creds = None
    if os.path.exists(TOKEN_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_PATH, SCOPES)
            creds = flow.run_local_server(port=0)
        os.makedirs(os.path.dirname(TOKEN_PATH), exist_ok=True)
        with open(TOKEN_PATH, "w") as token:
            token.write(creds.to_json())
    return creds


def get_gmail_service():
    creds = get_google_credentials()
    return build("gmail", "v1", credentials=creds)


def decode_body(payload: dict) -> str:
    """Recursively decode email body from MIME parts."""
    body_text = ""

    if "parts" in payload:
        for part in payload["parts"]:
            body_text += decode_body(part)
    else:
        mime_type = payload.get("mimeType", "")
        data = payload.get("body", {}).get("data", "")
        if data and "text" in mime_type:
            try:
                body_text += base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
            except Exception:
                pass

    return body_text


def get_header(headers: list, name: str) -> str:
    for h in headers:
        if h["name"].lower() == name.lower():
            return h["value"]
    return ""


def fetch_thread(service, thread_id: str) -> dict:
    """Fetch a full email thread and return structured data."""
    thread = service.users().threads().get(userId="me", id=thread_id, format="full").execute()
    messages = thread.get("messages", [])

    participants = set()
    subject = ""
    last_date = None
    full_content_parts = []

    for msg in messages:
        headers = msg.get("payload", {}).get("headers", [])
        msg_subject = get_header(headers, "Subject")
        if msg_subject and not subject:
            subject = msg_subject

        sender = get_header(headers, "From")
        to = get_header(headers, "To")
        cc = get_header(headers, "Cc")
        date_str = get_header(headers, "Date")

        if sender:
            participants.add(sender)
        for addr in (to + "," + cc).split(","):
            addr = addr.strip()
            if addr:
                participants.add(addr)

        # Parse date
        msg_date = None
        if date_str:
            for fmt in [
                "%a, %d %b %Y %H:%M:%S %z",
                "%a, %d %b %Y %H:%M:%S %Z",
                "%d %b %Y %H:%M:%S %z",
            ]:
                try:
                    msg_date = datetime.strptime(date_str[:31], fmt)
                    break
                except ValueError:
                    continue
        if msg_date and (last_date is None or msg_date > last_date):
            last_date = msg_date

        body = decode_body(msg.get("payload", {}))
        if body.strip():
            full_content_parts.append(
                f"--- メッセージ ({date_str}) ---\nFrom: {sender}\nTo: {to}\n\n{body.strip()}"
            )

    return {
        "thread_id": thread_id,
        "subject": subject,
        "participants": list(participants),
        "message_count": len(messages),
        "last_message_date": last_date,
        "raw_content": "\n\n".join(full_content_parts),
    }


def list_threads(
    service,
    max_results: int = 20,
    query: str = "",
    label_ids: Optional[list] = None,
) -> list[dict]:
    """List recent email threads."""
    params = {
        "userId": "me",
        "maxResults": max_results,
    }
    if query:
        params["q"] = query
    if label_ids:
        params["labelIds"] = label_ids

    result = service.users().threads().list(**params).execute()
    threads = result.get("threads", [])

    thread_list = []
    for t in threads:
        # Get minimal info for listing
        thread_data = service.users().threads().get(
            userId="me", id=t["id"], format="metadata",
            metadataHeaders=["Subject", "From", "Date"]
        ).execute()
        messages = thread_data.get("messages", [])
        if not messages:
            continue
        first_msg = messages[0]
        headers = first_msg.get("payload", {}).get("headers", [])
        subject = get_header(headers, "Subject") or "(件名なし)"
        sender = get_header(headers, "From") or ""
        date_str = get_header(headers, "Date") or ""
        thread_list.append({
            "id": t["id"],
            "subject": subject,
            "sender": sender,
            "date": date_str,
            "message_count": len(messages),
        })

    return thread_list
