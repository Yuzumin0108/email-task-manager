import json
import os
from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()

client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

ANALYSIS_PROMPT = """以下のメールスレッドを詳細に分析してください。

メールスレッド:
{email_content}

以下の形式でJSON形式で回答してください（日本語で）:

{{
  "summary": "スレッド全体の要約（3〜5文）",
  "agenda": "このメールのやり取りで話し合われた主な議題・テーマ（箇条書きで）",
  "conclusions": "話し合いの結論・合意事項（箇条書きで）",
  "next_steps": [
    {{
      "task": "タスクの内容",
      "assignee": "担当者名またはメールアドレス（不明な場合は null）",
      "due_date": "期限（YYYY-MM-DD形式、不明な場合は null）",
      "priority": "high/medium/low（重要度に基づいて判断）"
    }}
  ],
  "key_participants": ["主要な参加者のメールアドレスまたは名前のリスト"],
  "topics": ["主要なトピック・キーワードのリスト"]
}}

注意:
- next_stepsには具体的なアクションアイテムのみを含めること
- 担当者が明記されていない場合は null にすること
- 期限が明記されていない場合は null にすること
- 必ずJSON形式のみで回答し、前後の説明文は不要です
"""


def analyze_email_thread(email_content: str, subject: str = "") -> dict:
    """
    Analyze an email thread using Claude and extract structured information.
    Returns a dict with summary, agenda, conclusions, next_steps, etc.
    """
    prompt = ANALYSIS_PROMPT.format(email_content=email_content[:15000])

    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=4096,
        messages=[{"role": "user", "content": prompt}],
    )

    raw = response.content[0].text.strip()

    # Extract JSON from response (handle cases where model adds extra text)
    if "```json" in raw:
        raw = raw.split("```json")[1].split("```")[0].strip()
    elif "```" in raw:
        raw = raw.split("```")[1].split("```")[0].strip()

    result = json.loads(raw)
    return result


def generate_task_title(task_description: str) -> str:
    """Generate a concise task title from a description."""
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=100,
        messages=[{
            "role": "user",
            "content": f"以下のタスク説明から、簡潔なタイトル（20文字以内）を生成してください。タイトルのみ回答してください:\n{task_description}"
        }],
    )
    return response.content[0].text.strip()
