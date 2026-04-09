"""
ローカルに保存したOutlookメールファイル（.eml / .msg）を読み込むモジュール。

使い方:
  1. Outlookでメールを右クリック → 「名前を付けて保存」→ .eml または .msg 形式で保存
  2. 保存したファイルを emails_input/ フォルダに入れる
  3. アプリがそのファイルを自動的に読み込んで分析する
"""

import os
import email
import email.policy
from datetime import datetime
from pathlib import Path
from typing import Optional

EMAILS_INPUT_DIR = os.getenv("EMAILS_INPUT_DIR", "emails_input")


def ensure_input_dir():
    Path(EMAILS_INPUT_DIR).mkdir(exist_ok=True)


def load_eml_file(filepath: str) -> dict:
    """Parse a .eml file and return structured data."""
    with open(filepath, "rb") as f:
        msg = email.message_from_binary_file(f, policy=email.policy.default)

    subject = msg.get("Subject", "") or ""
    sender = msg.get("From", "") or ""
    to = msg.get("To", "") or ""
    cc = msg.get("Cc", "") or ""
    date_str = msg.get("Date", "") or ""

    # Parse date
    parsed_date = None
    try:
        from email.utils import parsedate_to_datetime
        parsed_date = parsedate_to_datetime(date_str)
    except Exception:
        pass

    # Extract body
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            ct = part.get_content_type()
            if ct == "text/plain":
                try:
                    body += part.get_content() or ""
                except Exception:
                    pass
    else:
        try:
            body = msg.get_content() or ""
        except Exception:
            body = ""

    participants = set()
    for addr in (sender + "," + to + "," + cc).split(","):
        a = addr.strip()
        if a:
            participants.add(a)

    content = f"Subject: {subject}\nFrom: {sender}\nTo: {to}\nDate: {date_str}\n\n{body.strip()}"

    return {
        "file_path": filepath,
        "subject": subject,
        "sender": sender,
        "participants": list(participants),
        "date": parsed_date,
        "date_str": date_str,
        "raw_content": content,
    }


def load_msg_file(filepath: str) -> dict:
    """Parse a .msg (Outlook) file using extract-msg library."""
    try:
        import extract_msg
        msg = extract_msg.openMsg(filepath)

        subject = msg.subject or ""
        sender = msg.sender or ""
        to = msg.to or ""
        cc = msg.cc or ""
        date = msg.date  # datetime object
        body = msg.body or ""

        participants = set()
        for addr in (sender + "," + to + "," + cc).split(","):
            a = addr.strip()
            if a:
                participants.add(a)

        date_str = date.strftime("%Y-%m-%d %H:%M") if date else ""
        content = f"Subject: {subject}\nFrom: {sender}\nTo: {to}\nDate: {date_str}\n\n{body.strip()}"

        return {
            "file_path": filepath,
            "subject": subject,
            "sender": sender,
            "participants": list(participants),
            "date": date,
            "date_str": date_str,
            "raw_content": content,
        }
    except ImportError:
        raise RuntimeError(
            ".msgファイルを読み込むには extract-msg が必要です。\n"
            "pip install extract-msg を実行してください。"
        )


def list_email_files() -> list[dict]:
    """List all .eml and .msg files in the input directory."""
    ensure_input_dir()
    files = []
    for p in sorted(Path(EMAILS_INPUT_DIR).iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.suffix.lower() in (".eml", ".msg"):
            files.append({
                "filename": p.name,
                "filepath": str(p),
                "ext": p.suffix.lower(),
                "size_kb": round(p.stat().st_size / 1024, 1),
                "modified": datetime.fromtimestamp(p.stat().st_mtime),
            })
    return files


def load_email_file(filepath: str) -> dict:
    """Load a single email file (.eml or .msg) and return parsed data."""
    ext = Path(filepath).suffix.lower()
    if ext == ".eml":
        return load_eml_file(filepath)
    elif ext == ".msg":
        return load_msg_file(filepath)
    else:
        raise ValueError(f"未対応のファイル形式です: {ext}")


def build_thread_content(email_data: dict) -> str:
    """Build thread content string for AI analysis."""
    return email_data["raw_content"]
