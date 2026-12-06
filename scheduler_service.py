"""In-process daily scheduler used by the StayScout Streamlit app."""

from __future__ import annotations

import logging
import threading
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from automation import Settings, load_settings, run_monitoring_cycle
from report_store import get_setting

logger = logging.getLogger("stayscout.scheduler")


class DailySchedulerService:
    """Manage one daily job in the same process that serves the Streamlit app."""

    def __init__(self) -> None:
        self._scheduler: BackgroundScheduler | None = None
        self._lock = threading.RLock()
        self._last_error: str | None = None

    def start(self, settings: Settings | None = None) -> dict[str, Any]:
        """Start the scheduler once; repeated Streamlit reruns are idempotent."""
        settings = settings or load_settings()
        with self._lock:
            if self._scheduler and self._scheduler.running:
                hour, minute = map(int, settings.daily_time.split(":"))
                trigger = CronTrigger(
                    hour=hour,
                    minute=minute,
                    timezone=settings.timezone,
                )
                job = self._scheduler.get_job("daily-hotel-monitor")
                if job:
                    job = self._scheduler.modify_job(
                        "daily-hotel-monitor", args=[settings]
                    )
                    job = self._scheduler.reschedule_job(
                        "daily-hotel-monitor", trigger=trigger
                    )
                return {
                    "running": True,
                    "next_run": job.next_run_time if job else None,
                    "error": self._last_error,
                }

            hour, minute = map(int, settings.daily_time.split(":"))
            scheduler = BackgroundScheduler(timezone=settings.timezone)
            scheduler.add_job(
                self._run_job,
                trigger=CronTrigger(
                    hour=hour,
                    minute=minute,
                    timezone=settings.timezone,
                ),
                args=[settings],
                id="daily-hotel-monitor",
                name="Daily hotel monitor and email digest",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
            scheduler.start()
            self._scheduler = scheduler
            self._last_error = None
            job = scheduler.get_job("daily-hotel-monitor")
            logger.info(
                "In-app daily monitor started; next run is %s (%s).",
                job.next_run_time if job else "unknown",
                settings.timezone,
            )
            return {
                "running": True,
                "next_run": job.next_run_time if job else None,
                "error": None,
            }

    def start_if_enabled(self) -> dict[str, Any]:
        """Auto-start on app launch unless the user has explicitly paused it."""
        enabled = get_setting("daily_scheduler_enabled")
        if enabled == "false":
            return {"running": False, "next_run": None, "error": None}
        try:
            return self.start()
        except Exception as exc:
            # Surface configuration problems in the dashboard; avoid logging secrets.
            self._last_error = str(exc)
            logger.warning("Daily monitor is not configured (%s).", type(exc).__name__)
            return {"running": False, "next_run": None, "error": self._last_error}

    def stop(self) -> None:
        """Stop the in-process scheduler; the setting is persisted by the UI."""
        with self._lock:
            if self._scheduler and self._scheduler.running:
                self._scheduler.shutdown(wait=False)
            self._scheduler = None
            logger.info("In-app daily monitor paused.")

    def status(self) -> dict[str, Any]:
        with self._lock:
            if not self._scheduler or not self._scheduler.running:
                return {"running": False, "next_run": None, "error": self._last_error}
            job = self._scheduler.get_job("daily-hotel-monitor")
            return {
                "running": True,
                "next_run": job.next_run_time if job else None,
                "error": self._last_error,
            }

    @staticmethod
    def _run_job(settings: Settings) -> None:
        try:
            run_monitoring_cycle(settings)
        except Exception as exc:
            logger.error(
                "Scheduled hotel run failed (%s). Check the report dashboard and app logs.",
                type(exc).__name__,
            )


# Streamlit reruns the app script, but imported modules remain cached. This singleton
# keeps one scheduler thread alive while the Streamlit server process is running.
daily_scheduler = DailySchedulerService()
