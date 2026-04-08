from datetime import datetime, timedelta
from typing import Optional
from googleapiclient.discovery import build
from gmail_client import get_google_credentials


def get_calendar_service():
    creds = get_google_credentials()
    return build("calendar", "v3", credentials=creds)


def create_task_event(
    title: str,
    description: str,
    due_date: datetime,
    assignee_email: Optional[str] = None,
    calendar_id: str = "primary",
) -> dict:
    """Create a Google Calendar event for a task deadline."""
    service = get_calendar_service()

    event = {
        "summary": f"[タスク期限] {title}",
        "description": description,
        "start": {
            "date": due_date.strftime("%Y-%m-%d"),
        },
        "end": {
            "date": (due_date + timedelta(days=1)).strftime("%Y-%m-%d"),
        },
        "reminders": {
            "useDefault": False,
            "overrides": [
                {"method": "email", "minutes": 24 * 60},  # 1 day before
                {"method": "popup", "minutes": 60},        # 1 hour before
            ],
        },
    }

    if assignee_email and "@" in assignee_email:
        event["attendees"] = [{"email": assignee_email}]

    created = service.events().insert(calendarId=calendar_id, body=event).execute()
    return created


def list_upcoming_events(days: int = 30, calendar_id: str = "primary") -> list[dict]:
    """List upcoming calendar events within the next N days."""
    service = get_calendar_service()

    now = datetime.utcnow()
    time_min = now.isoformat() + "Z"
    time_max = (now + timedelta(days=days)).isoformat() + "Z"

    result = service.events().list(
        calendarId=calendar_id,
        timeMin=time_min,
        timeMax=time_max,
        singleEvents=True,
        orderBy="startTime",
        maxResults=50,
    ).execute()

    events = result.get("items", [])
    return [
        {
            "id": e.get("id"),
            "title": e.get("summary", ""),
            "start": e.get("start", {}).get("dateTime") or e.get("start", {}).get("date"),
            "end": e.get("end", {}).get("dateTime") or e.get("end", {}).get("date"),
            "description": e.get("description", ""),
        }
        for e in events
    ]


def delete_event(event_id: str, calendar_id: str = "primary") -> None:
    """Delete a calendar event."""
    service = get_calendar_service()
    service.events().delete(calendarId=calendar_id, eventId=event_id).execute()
