#!/usr/bin/env python3
"""Secretary CLI — 45分タスク + 15分バッファのGoogle Calendar連携スケジュール管理"""

from __future__ import annotations

from datetime import datetime, timedelta, date
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

import typer
from rich.console import Console
from rich.table import Table
from rich import box

app = typer.Typer(
    help="秘書CLI — 45分タスク / 15分バッファでスケジュール管理",
    no_args_is_help=True,
)
console = Console()

CONFIG_DIR = Path.home() / ".secretary"
TOKEN_FILE = CONFIG_DIR / "token.json"
CREDS_FILE = CONFIG_DIR / "credentials.json"

SCOPES = ["https://www.googleapis.com/auth/calendar"]
TZ = ZoneInfo("Asia/Tokyo")

SLOT_MIN = 45        # タスク時間
BUFFER_MIN = 15      # バッファ
BLOCK_MIN = SLOT_MIN + BUFFER_MIN  # 60分 / スロット
WORK_START = 9       # 業務開始時刻
WORK_END = 18        # 業務終了時刻
CALENDAR_ID = "primary"


# ── Google Calendar ────────────────────────────────────────────────────────────

def get_service():
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build

    creds = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not CREDS_FILE.exists():
                console.print(f"[red]credentials.json が見つかりません[/red]")
                console.print(f"  配置先: [bold]{CREDS_FILE}[/bold]")
                console.print("  secretary setup を実行してセットアップ手順を確認してください。")
                raise typer.Exit(1)
            flow = InstalledAppFlow.from_client_secrets_file(str(CREDS_FILE), SCOPES)
            creds = flow.run_local_server(port=0)

        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        TOKEN_FILE.write_text(creds.to_json())

    return build("calendar", "v3", credentials=creds)


def fetch_events(service, target_date: date) -> list:
    day_start = datetime(target_date.year, target_date.month, target_date.day, 0, 0, tzinfo=TZ)
    day_end = day_start + timedelta(days=1)
    result = service.events().list(
        calendarId=CALENDAR_ID,
        timeMin=day_start.isoformat(),
        timeMax=day_end.isoformat(),
        singleEvents=True,
        orderBy="startTime",
    ).execute()
    return result.get("items", [])


# ── スロット計算 ───────────────────────────────────────────────────────────────

def all_slots(target_date: date) -> list[datetime]:
    """指定日の全スロット開始時刻リスト（9:00〜18:00）"""
    slots = []
    dt = datetime(target_date.year, target_date.month, target_date.day, WORK_START, 0, tzinfo=TZ)
    work_end = datetime(target_date.year, target_date.month, target_date.day, WORK_END, 0, tzinfo=TZ)
    while dt + timedelta(minutes=SLOT_MIN) <= work_end:
        slots.append(dt)
        dt += timedelta(minutes=BLOCK_MIN)
    return slots


def busy_ranges(events: list) -> list[tuple[datetime, datetime]]:
    ranges = []
    for e in events:
        s = e["start"].get("dateTime")
        en = e["end"].get("dateTime")
        if s and en:
            ranges.append((
                datetime.fromisoformat(s).astimezone(TZ),
                datetime.fromisoformat(en).astimezone(TZ),
            ))
    return ranges


def is_free(slot_start: datetime, busy: list[tuple]) -> bool:
    slot_end = slot_start + timedelta(minutes=SLOT_MIN)
    return not any(
        not (slot_end <= b_start or slot_start >= b_end)
        for b_start, b_end in busy
    )


def free_slots(service, target_date: date, skip_past: bool = True) -> list[datetime]:
    events = fetch_events(service, target_date)
    busy = busy_ranges(events)
    now = datetime.now(TZ)
    result = []
    for s in all_slots(target_date):
        if skip_past and s + timedelta(minutes=SLOT_MIN) <= now:
            continue
        if is_free(s, busy):
            result.append(s)
    return result


def next_free_slot(service, target_date: date) -> Optional[datetime]:
    slots = free_slots(service, target_date)
    return slots[0] if slots else None


# ── ユーティリティ ─────────────────────────────────────────────────────────────

DOW = ["月", "火", "水", "木", "金", "土", "日"]


def parse_date(date_str: Optional[str]) -> date:
    if not date_str or date_str in ("today", "今日"):
        return date.today()
    if date_str in ("tomorrow", "明日"):
        return date.today() + timedelta(days=1)
    for fmt in ("%Y-%m-%d", "%m-%d", "%m/%d"):
        try:
            d = datetime.strptime(date_str, fmt)
            if fmt in ("%m-%d", "%m/%d"):
                d = d.replace(year=date.today().year)
            return d.date()
        except ValueError:
            continue
    console.print(f"[red]日付フォーマットエラー: {date_str}[/red]  例: 2025-05-10 / 05-10 / today")
    raise typer.Exit(1)


def date_header(target_date: date) -> str:
    return f"{target_date.strftime('%Y年%m月%d日')}（{DOW[target_date.weekday()]}）"


# ── コマンド ──────────────────────────────────────────────────────────────────

@app.command()
def add(
    title: str = typer.Argument(..., help="予定のタイトル"),
    date_str: Optional[str] = typer.Option(None, "--date", "-d", help="日付 (YYYY-MM-DD / today / tomorrow)"),
    time_str: Optional[str] = typer.Option(None, "--time", "-t", help="開始時刻 HH:MM（省略で次の空きスロット）"),
    description: str = typer.Option("", "--desc", "-D", help="詳細メモ"),
):
    """予定を追加（45分 + 15分バッファ）"""
    service = get_service()
    target_date = parse_date(date_str)

    if time_str:
        h, m = map(int, time_str.split(":"))
        start = datetime(target_date.year, target_date.month, target_date.day, h, m, tzinfo=TZ)
    else:
        start = next_free_slot(service, target_date)
        if not start:
            console.print(f"[yellow]{date_header(target_date)} に空きスロットがありません。[/yellow]")
            raise typer.Exit(1)

    end = start + timedelta(minutes=SLOT_MIN)

    event = {
        "summary": title,
        "description": description,
        "start": {"dateTime": start.isoformat(), "timeZone": "Asia/Tokyo"},
        "end": {"dateTime": end.isoformat(), "timeZone": "Asia/Tokyo"},
        "reminders": {
            "useDefault": False,
            "overrides": [
                {"method": "popup", "minutes": 15},
                {"method": "popup", "minutes": 5},
            ],
        },
    }

    created = service.events().insert(calendarId=CALENDAR_ID, body=event).execute()
    console.print(f"\n[green]✓ 追加完了[/green]")
    console.print(f"  [bold]{title}[/bold]")
    console.print(f"  {start.strftime('%Y-%m-%d')}  {start.strftime('%H:%M')} 〜 {end.strftime('%H:%M')}  (45分)")
    if description:
        console.print(f"  メモ: {description}")
    console.print(f"  [dim]ID: {created['id']}[/dim]\n")


@app.command()
def today():
    """今日のスケジュールを表示"""
    _show_schedule(date.today())


@app.command()
def show(
    date_str: Optional[str] = typer.Argument(None, help="日付 (YYYY-MM-DD / today / tomorrow)"),
):
    """スケジュールを表示"""
    _show_schedule(parse_date(date_str))


def _show_schedule(target_date: date):
    service = get_service()
    events = fetch_events(service, target_date)

    console.print(f"\n[bold cyan]📅  {date_header(target_date)}[/bold cyan]\n")

    if not events:
        console.print("  [dim]予定なし[/dim]\n")
        return

    now = datetime.now(TZ)
    table = Table(box=box.ROUNDED, show_header=True, header_style="bold dim")
    table.add_column("時刻", style="cyan", width=13, no_wrap=True)
    table.add_column("予定", min_width=20)
    table.add_column("ID", style="dim", width=22)

    for e in events:
        s_raw = e["start"].get("dateTime", e["start"].get("date", ""))
        en_raw = e["end"].get("dateTime", e["end"].get("date", ""))
        title = e.get("summary", "(無題)")
        eid = e.get("id", "")

        if "T" in s_raw:
            s = datetime.fromisoformat(s_raw).astimezone(TZ)
            en = datetime.fromisoformat(en_raw).astimezone(TZ)
            time_label = f"{s.strftime('%H:%M')}〜{en.strftime('%H:%M')}"
            if s <= now < en:
                title = f"[green]▶ {title}[/green]"
            elif en <= now:
                title = f"[dim]{title}[/dim]"
        else:
            time_label = "終日"

        short_id = eid[:18] + "…" if len(eid) > 18 else eid
        table.add_row(time_label, title, short_id)

    console.print(table)
    console.print()


@app.command()
def slots(
    date_str: Optional[str] = typer.Argument(None, help="日付 (YYYY-MM-DD / today / tomorrow)"),
):
    """空きスロットを表示"""
    service = get_service()
    target_date = parse_date(date_str)
    available = free_slots(service, target_date)

    console.print(f"\n[bold]空きスロット — {date_header(target_date)}[/bold]")
    console.print(f"[dim]45分タスク / 15分バッファ[/dim]\n")

    if not available:
        console.print("  [yellow]空きスロットなし[/yellow]\n")
    else:
        for s in available:
            en = s + timedelta(minutes=SLOT_MIN)
            console.print(f"  [green]○[/green]  {s.strftime('%H:%M')} 〜 {en.strftime('%H:%M')}")
        console.print()


@app.command()
def week(
    date_str: Optional[str] = typer.Argument(None, help="週内の任意の日付（省略で今週）"),
):
    """今週のスケジュールを表示"""
    service = get_service()
    base = parse_date(date_str)
    monday = base - timedelta(days=base.weekday())

    for i in range(5):  # 月〜金
        d = monday + timedelta(days=i)
        events = fetch_events(service, d)
        label = date_header(d)

        if not events:
            console.print(f"[dim]{label}  — 予定なし[/dim]")
            continue

        console.print(f"\n[bold cyan]{label}[/bold cyan]")
        now = datetime.now(TZ)
        for e in events:
            s_raw = e["start"].get("dateTime", "")
            en_raw = e["end"].get("dateTime", "")
            title = e.get("summary", "(無題)")
            if s_raw and "T" in s_raw:
                s = datetime.fromisoformat(s_raw).astimezone(TZ)
                en = datetime.fromisoformat(en_raw).astimezone(TZ)
                marker = "[green]▶[/green]" if s <= now < en else " "
                console.print(f"  {marker} {s.strftime('%H:%M')}〜{en.strftime('%H:%M')}  {title}")
            else:
                console.print(f"    終日  {title}")
    console.print()


@app.command()
def remove(
    event_id: str = typer.Argument(..., help="削除するイベントID（showコマンドで確認）"),
):
    """予定を削除"""
    service = get_service()
    try:
        service.events().delete(calendarId=CALENDAR_ID, eventId=event_id).execute()
        console.print(f"[red]✗[/red] 削除しました: {event_id}")
    except Exception as e:
        console.print(f"[red]削除失敗:[/red] {e}")
        raise typer.Exit(1)


@app.command()
def setup():
    """セットアップ手順を表示"""
    console.print("""
[bold]秘書CLI — Google Calendarセットアップ[/bold]

[bold yellow]1. Google Cloud Console でプロジェクト作成[/bold yellow]
   https://console.cloud.google.com/

[bold yellow]2. Google Calendar API を有効化[/bold yellow]
   APIとサービス > ライブラリ > "Google Calendar API" > 有効にする

[bold yellow]3. OAuth 2.0 認証情報を作成[/bold yellow]
   APIとサービス > 認証情報 > 認証情報を作成 > OAuthクライアントID
   アプリの種類: デスクトップアプリ

[bold yellow]4. credentials.json をダウンロードして配置[/bold yellow]
   配置先: [cyan]~/.secretary/credentials.json[/cyan]

[bold yellow]5. 初回認証（ブラウザが開きます）[/bold yellow]
   secretary today

[dim]設定ディレクトリ: ~/.secretary/[/dim]
""")


if __name__ == "__main__":
    app()
