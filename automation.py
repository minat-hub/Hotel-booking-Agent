"""Daily scheduled hotel monitor and email digest sender.

It can run independently of the main application.
Run with ``uv run python automation.py`` and keep the process running.
"""
"""Daily hotel collection and email digest workflow shared with the in-app scheduler."""

from __future__ import annotations

import argparse
import logging
import os
import smtplib
import ssl
from dataclasses import dataclass
from datetime import date, datetime, tzinfo
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from dotenv import load_dotenv
from email_validator import EmailNotValidError, validate_email
from tzlocal import get_localzone

from hotel_agents import HotelResearchCrew, SearchCriteria
from report_store import get_setting, save_report


PROJECT_DIR = Path(__file__).resolve().parent
load_dotenv(PROJECT_DIR / ".env")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger("stayscout.automation")


@dataclass(frozen=True)
class Settings:
    browserbase_api_key: str
    location: str
    check_in: date
    check_out: date
    adults: int
    daily_time: str
    timezone: tzinfo
    smtp_host: str
    smtp_port: int
    smtp_username: str
    smtp_password: str
    email_from: str
    email_to: str


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ValueError(f"Set {name} in your .env file before starting automation.")
    return value


def load_settings() -> Settings:
    browserbase_key = _required("BROWSERBASE_API_KEY")
    location = _required("WATCH_LOCATION")
    check_in = date.fromisoformat(_required("WATCH_CHECK_IN"))
    check_out = date.fromisoformat(_required("WATCH_CHECK_OUT"))
    if check_out <= check_in:
        raise ValueError("WATCH_CHECK_OUT must be later than WATCH_CHECK_IN.")

    adults = int(os.environ.get("WATCH_ADULTS", "2"))
    if not 1 <= adults <= 10:
        raise ValueError("WATCH_ADULTS must be between 1 and 10.")

    daily_time = os.environ.get("DAILY_RUN_TIME", "09:00").strip()
    try:
        run_at = datetime.strptime(daily_time, "%H:%M")
    except ValueError as exc:
        raise ValueError("DAILY_RUN_TIME must use 24-hour HH:MM format.") from exc

    timezone_name = os.environ.get("SCHEDULE_TIMEZONE", "").strip()
    try:
        timezone = (
            ZoneInfo(timezone_name)
            if timezone_name
            else get_localzone()
        )
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown SCHEDULE_TIMEZONE: {timezone_name}") from exc

    recipient = get_setting("report_to_email") or os.environ.get(
        "REPORT_TO_EMAIL", ""
    ).strip()
    if not recipient:
        raise ValueError(
            "Save a report recipient in the dashboard or set REPORT_TO_EMAIL in .env."
        )
    try:
        recipient = validate_email(
            recipient, check_deliverability=False
        ).normalized
    except EmailNotValidError as exc:
        raise ValueError(
            "The saved report recipient is invalid; correct it in the dashboard."
        ) from exc

    return Settings(
        browserbase_api_key=browserbase_key,
        location=location,
        check_in=check_in,
        check_out=check_out,
        adults=adults,
        daily_time=run_at.strftime("%H:%M"),
        timezone=timezone,
        smtp_host=_required("SMTP_HOST"),
        smtp_port=int(os.environ.get("SMTP_PORT", "587")),
        smtp_username=_required("SMTP_USERNAME"),
        smtp_password=_required("SMTP_PASSWORD"),
        email_from=_required("REPORT_FROM_EMAIL"),
        email_to=recipient,
    )


def send_summary_email(summary: str, settings: Settings) -> None:
    message = EmailMessage()
    message["Subject"] = f"StayScout hotel report — {settings.location}"
    message["From"] = settings.email_from
    message["To"] = settings.email_to
    message.set_content(summary)

    tls_context = ssl.create_default_context()
    if settings.smtp_port == 465:
        with smtplib.SMTP_SSL(
            settings.smtp_host, settings.smtp_port, context=tls_context, timeout=30
        ) as server:
            server.login(settings.smtp_username, settings.smtp_password)
            server.send_message(message)
    else:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30) as server:
            server.ehlo()
            server.starttls(context=tls_context)
            server.ehlo()
            server.login(settings.smtp_username, settings.smtp_password)
            server.send_message(message)


def run_monitoring_cycle(settings: Settings | None = None) -> str:
    settings = settings or load_settings()
    os.environ["BROWSERBASE_API_KEY"] = settings.browserbase_api_key
    crew = HotelResearchCrew()
    model_ready, model_status = crew.decision_agent.is_available()
    if not model_ready:
        raise RuntimeError(f"Local agent model is unavailable: {model_status}")
    criteria = SearchCriteria(
        location=settings.location,
        check_in=settings.check_in,
        check_out=settings.check_out,
        adults=settings.adults,
    )
    logger.info("Starting scheduled hotel scan for %s", criteria.description)
    result = crew.run(
        criteria,
        "Find the best available deals; prefer lower prices without ignoring guest ratings.",
    )

    # Persist before delivery so a temporary SMTP failure does not lose the run.
    report_id = save_report(result)
    send_summary_email(result.summary, settings)
    logger.info(
        "Saved report %s and emailed digest (%s listing(s)); local agent model: %s",
        report_id,
        len(result.offers),
        result.coordinator_model,
    )
    return result.summary


def main() -> None:
    parser = argparse.ArgumentParser(description="StayScout daily hotel monitor")
    parser.add_argument(
        "--run-now",
        action="store_true",
        help="Run one collection and email immediately instead of waiting for the schedule.",
    )
    args = parser.parse_args()

    settings = load_settings()
    if args.run_now:
        try:
            summary = run_monitoring_cycle(settings)
            print(summary)
        except Exception as exc:
            logger.error(
                "One-time run failed (%s). Check Browserbase, provider access, "
                "SMTP settings, and the local log output.",
                type(exc).__name__,
            )
            raise SystemExit(1) from None
        return

    hour, minute = map(int, settings.daily_time.split(":"))
    scheduler = BlockingScheduler(timezone=settings.timezone)
    trigger = CronTrigger(
        hour=hour,
        minute=minute,
        timezone=settings.timezone,
    )
    scheduler.add_job(
        lambda: _scheduled_run(settings),
        trigger=trigger,
        id="daily-hotel-monitor",
        name="Daily hotel monitor and email digest",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    next_run = trigger.get_next_fire_time(None, datetime.now(settings.timezone))
    logger.info(
        "Daily hotel monitor scheduled for %s (%s). Keep this process running.",
        settings.daily_time,
        settings.timezone,
    )
    logger.info("Next run: %s", next_run)
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scheduler stopped.")


def _scheduled_run(settings: Settings) -> None:
    try:
        run_monitoring_cycle(settings)
    except Exception as exc:
        logger.error(
            "Scheduled run failed (%s). Report was not emailed; "
            "check Browserbase/provider access and SMTP configuration.",
            type(exc).__name__,
        )


if __name__ == "__main__":
    main()
