import json
import os
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, Depends, HTTPException, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from dotenv import load_dotenv

from models import (
    EmailThread, Task, TaskStatus, TaskPriority,
    get_db, create_tables
)
from gmail_client import get_gmail_service, list_threads, fetch_thread
from analyzer import analyze_email_thread
from gcal_client import create_task_event, list_upcoming_events, delete_event

load_dotenv()

app = FastAPI(title="Email Task Manager", version="1.0.0")
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

create_tables()


# ─── Helper ───────────────────────────────────────────────────────────────────

def parse_date(date_str: Optional[str]) -> Optional[datetime]:
    if not date_str:
        return None
    for fmt in ["%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%dT%H:%M:%S"]:
        try:
            return datetime.strptime(date_str, fmt)
        except ValueError:
            continue
    return None


# ─── Dashboard ────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, db: Session = Depends(get_db)):
    threads = db.query(EmailThread).order_by(EmailThread.updated_at.desc()).limit(10).all()
    tasks = db.query(Task).filter(Task.status != TaskStatus.DONE).order_by(Task.due_date).all()

    # Upcoming calendar events
    calendar_events = []
    try:
        calendar_events = list_upcoming_events(days=30)
    except Exception:
        pass

    todo_count = db.query(Task).filter(Task.status == TaskStatus.TODO).count()
    in_progress_count = db.query(Task).filter(Task.status == TaskStatus.IN_PROGRESS).count()
    done_count = db.query(Task).filter(Task.status == TaskStatus.DONE).count()

    return templates.TemplateResponse("index.html", {
        "request": request,
        "threads": threads,
        "tasks": tasks,
        "calendar_events": calendar_events,
        "todo_count": todo_count,
        "in_progress_count": in_progress_count,
        "done_count": done_count,
    })


# ─── Email Threads ─────────────────────────────────────────────────────────────

@app.get("/emails", response_class=HTMLResponse)
async def email_list(
    request: Request,
    query: str = "",
    max_results: int = 20,
    db: Session = Depends(get_db),
):
    """Show Gmail thread list and already-analyzed threads."""
    gmail_threads = []
    error = None
    try:
        service = get_gmail_service()
        gmail_threads = list_threads(service, max_results=max_results, query=query)
    except FileNotFoundError:
        error = "Google認証情報が見つかりません。credentials/credentials.json を設置し、/auth にアクセスしてください。"
    except Exception as e:
        error = f"Gmailへの接続に失敗しました: {str(e)}"

    analyzed_threads = db.query(EmailThread).order_by(EmailThread.updated_at.desc()).all()
    analyzed_ids = {t.gmail_thread_id for t in analyzed_threads}

    return templates.TemplateResponse("emails.html", {
        "request": request,
        "gmail_threads": gmail_threads,
        "analyzed_threads": analyzed_threads,
        "analyzed_ids": analyzed_ids,
        "query": query,
        "error": error,
    })


@app.post("/emails/{thread_id}/analyze")
async def analyze_thread(thread_id: str, db: Session = Depends(get_db)):
    """Fetch a Gmail thread and analyze it with Claude AI."""
    # Check if already analyzed
    existing = db.query(EmailThread).filter(
        EmailThread.gmail_thread_id == thread_id
    ).first()

    try:
        service = get_gmail_service()
        thread_data = fetch_thread(service, thread_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Gmailの取得に失敗: {str(e)}")

    try:
        analysis = analyze_email_thread(
            thread_data["raw_content"],
            thread_data["subject"],
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"AI分析に失敗: {str(e)}")

    # Save or update thread
    if existing:
        record = existing
    else:
        record = EmailThread(gmail_thread_id=thread_id)
        db.add(record)

    record.subject = thread_data["subject"]
    record.participants = json.dumps(thread_data["participants"], ensure_ascii=False)
    record.message_count = thread_data["message_count"]
    record.last_message_date = thread_data["last_message_date"]
    record.summary = analysis.get("summary", "")
    record.agenda = analysis.get("agenda", "")
    record.conclusions = analysis.get("conclusions", "")
    record.next_steps = json.dumps(analysis.get("next_steps", []), ensure_ascii=False)
    record.raw_content = thread_data["raw_content"]
    record.analyzed_at = datetime.utcnow()

    db.commit()
    db.refresh(record)

    # Auto-create tasks from next steps
    next_steps = analysis.get("next_steps", [])
    for step in next_steps:
        task_title = step.get("task", "")
        if not task_title:
            continue
        due = parse_date(step.get("due_date"))
        priority_str = step.get("priority", "medium").lower()
        priority = TaskPriority.HIGH if priority_str == "high" else (
            TaskPriority.LOW if priority_str == "low" else TaskPriority.MEDIUM
        )
        task = Task(
            thread_id=record.id,
            title=task_title[:200],
            description=f"スレッド「{record.subject}」より抽出",
            assignee=step.get("assignee"),
            due_date=due,
            status=TaskStatus.TODO,
            priority=priority,
        )
        db.add(task)

    db.commit()
    return RedirectResponse(url=f"/emails/{record.id}", status_code=303)


@app.get("/emails/{thread_db_id}", response_class=HTMLResponse)
async def thread_detail(
    request: Request,
    thread_db_id: int,
    db: Session = Depends(get_db),
):
    thread = db.query(EmailThread).filter(EmailThread.id == thread_db_id).first()
    if not thread:
        raise HTTPException(status_code=404, detail="スレッドが見つかりません")

    next_steps = []
    try:
        next_steps = json.loads(thread.next_steps or "[]")
    except Exception:
        pass

    participants = []
    try:
        participants = json.loads(thread.participants or "[]")
    except Exception:
        pass

    return templates.TemplateResponse("thread.html", {
        "request": request,
        "thread": thread,
        "next_steps": next_steps,
        "participants": participants,
    })


@app.post("/emails/{thread_db_id}/delete")
async def delete_thread(thread_db_id: int, db: Session = Depends(get_db)):
    thread = db.query(EmailThread).filter(EmailThread.id == thread_db_id).first()
    if thread:
        db.delete(thread)
        db.commit()
    return RedirectResponse(url="/emails", status_code=303)


# ─── Tasks ────────────────────────────────────────────────────────────────────

@app.get("/tasks", response_class=HTMLResponse)
async def task_list(
    request: Request,
    status: str = "",
    db: Session = Depends(get_db),
):
    query = db.query(Task)
    if status:
        try:
            query = query.filter(Task.status == TaskStatus(status))
        except ValueError:
            pass
    tasks = query.order_by(Task.due_date.nullslast(), Task.created_at.desc()).all()

    return templates.TemplateResponse("tasks.html", {
        "request": request,
        "tasks": tasks,
        "current_status": status,
        "TaskStatus": TaskStatus,
        "TaskPriority": TaskPriority,
    })


@app.post("/tasks/create")
async def create_task(
    title: str = Form(...),
    description: str = Form(""),
    assignee: str = Form(""),
    due_date: str = Form(""),
    priority: str = Form("medium"),
    add_to_calendar: str = Form(""),
    db: Session = Depends(get_db),
):
    due = parse_date(due_date)
    priority_enum = TaskPriority.HIGH if priority == "high" else (
        TaskPriority.LOW if priority == "low" else TaskPriority.MEDIUM
    )
    task = Task(
        title=title,
        description=description,
        assignee=assignee or None,
        due_date=due,
        status=TaskStatus.TODO,
        priority=priority_enum,
    )
    db.add(task)
    db.commit()
    db.refresh(task)

    # Optionally add to Google Calendar
    if add_to_calendar and due:
        try:
            event = create_task_event(
                title=task.title,
                description=description,
                due_date=due,
                assignee_email=assignee if "@" in (assignee or "") else None,
            )
            task.calendar_event_id = event.get("id")
            db.commit()
        except Exception:
            pass

    return RedirectResponse(url="/tasks", status_code=303)


@app.post("/tasks/{task_id}/status")
async def update_task_status(
    task_id: int,
    status: str = Form(...),
    db: Session = Depends(get_db),
):
    task = db.query(Task).filter(Task.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="タスクが見つかりません")
    try:
        task.status = TaskStatus(status)
    except ValueError:
        raise HTTPException(status_code=400, detail="無効なステータス")
    db.commit()
    return RedirectResponse(url="/tasks", status_code=303)


@app.post("/tasks/{task_id}/calendar")
async def add_task_to_calendar(task_id: int, db: Session = Depends(get_db)):
    task = db.query(Task).filter(Task.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="タスクが見つかりません")
    if not task.due_date:
        raise HTTPException(status_code=400, detail="期限が設定されていません")

    try:
        event = create_task_event(
            title=task.title,
            description=task.description or "",
            due_date=task.due_date,
            assignee_email=task.assignee if task.assignee and "@" in task.assignee else None,
        )
        task.calendar_event_id = event.get("id")
        db.commit()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"カレンダー追加に失敗: {str(e)}")

    return RedirectResponse(url="/tasks", status_code=303)


@app.post("/tasks/{task_id}/delete")
async def delete_task(task_id: int, db: Session = Depends(get_db)):
    task = db.query(Task).filter(Task.id == task_id).first()
    if task:
        if task.calendar_event_id:
            try:
                delete_event(task.calendar_event_id)
            except Exception:
                pass
        db.delete(task)
        db.commit()
    return RedirectResponse(url="/tasks", status_code=303)


# ─── Calendar ─────────────────────────────────────────────────────────────────

@app.get("/calendar", response_class=HTMLResponse)
async def calendar_view(request: Request, days: int = 30):
    events = []
    error = None
    try:
        events = list_upcoming_events(days=days)
    except FileNotFoundError:
        error = "Google認証情報が設定されていません。"
    except Exception as e:
        error = f"カレンダーの取得に失敗しました: {str(e)}"

    return templates.TemplateResponse("calendar.html", {
        "request": request,
        "events": events,
        "days": days,
        "error": error,
    })


# ─── Auth ─────────────────────────────────────────────────────────────────────

@app.get("/auth")
async def auth_redirect():
    """Trigger Google OAuth flow (run locally)."""
    try:
        from gmail_client import get_google_credentials
        get_google_credentials()
        return {"message": "Google認証が完了しました。アプリケーションを使用できます。"}
    except Exception as e:
        return {"error": str(e)}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
