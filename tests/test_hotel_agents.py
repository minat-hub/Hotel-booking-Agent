import os
import json
import tempfile
import unittest
from dataclasses import asdict
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from urllib.request import Request

from hotel_agents import (
    HotelOffer,
    AgentDecision,
    HotelResearchCrew,
    LocalDecisionAgent,
    OfferAnalysisAgent,
    RecommendationAgent,
    SearchCriteria,
    SummaryAgent,
)
from browserbase import _page_matches_destination
from kayak import _apply_dates_and_adults, _choose_city_option
from automation import build_monitoring_criteria, load_settings
from report_store import get_recent_reports, get_setting, save_report, set_setting
from scheduler_service import DailySchedulerService


class OfferAnalysisAgentTests(unittest.TestCase):
    def test_extracts_currency_and_numeric_price(self):
        offers = OfferAnalysisAgent().run(
            [{"name": "City Hotel", "price": "CA$ 1,234.50 for 2 nights"}]
        )

        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].currency, "CA$")
        self.assertEqual(offers[0].price_value, 1234.50)

    def test_analyzes_kayak_native_listing_fields(self):
        offers = OfferAnalysisAgent().run(
            [
                {
                    "name": "Chelsea Hotel Toronto",
                    "url": "https://www.kayak.com/hotels/Chelsea-details",
                    "price": "$130 Book direct",
                    "rating": "8.1 Very good (7,677) 4 stars",
                    "location": "Downtown, Toronto",
                    "details": "Indoor pool, Hot tub",
                    "source": "kayak.com",
                }
            ]
        )

        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].name, "Chelsea Hotel Toronto")
        self.assertEqual(offers[0].price_value, 130.0)
        self.assertEqual(offers[0].location_text, "Downtown, Toronto")

    def test_deduplicates_same_name_and_url(self):
        offers = OfferAnalysisAgent().run(
            [
                {"name": "City Hotel", "url": "https://example.test/hotel"},
                {"name": "City Hotel", "url": "https://example.test/hotel"},
            ]
        )

        self.assertEqual(len(offers), 1)

    def test_lowest_price_sort_places_unknown_prices_last(self):
        offers = [
            HotelOffer(name="Unknown", url=""),
            HotelOffer(name="Expensive", url="", price_value=200),
            HotelOffer(name="Cheap", url="", price_value=100),
        ]

        ranked = RecommendationAgent().run(offers, "Lowest listed price")

        self.assertEqual([offer.name for offer in ranked], ["Cheap", "Expensive", "Unknown"])

    def test_highest_rating_sort_places_unrated_last(self):
        offers = [
            HotelOffer(name="Unrated", url=""),
            HotelOffer(name="Good", url="", rating_text="8.5 Very good"),
            HotelOffer(name="Great", url="", rating_text="9.2 Superb"),
        ]

        ranked = RecommendationAgent().run(offers, "Highest guest rating")

        self.assertEqual([offer.name for offer in ranked], ["Great", "Good", "Unrated"])

    def test_summary_uses_only_collected_offer_fields(self):
        criteria = SearchCriteria(
            location="Toronto",
            check_in=date(2026, 12, 10),
            check_out=date(2026, 12, 12),
            adults=2,
        )
        offer = HotelOffer(
            name="City Hotel",
            url="https://example.test/hotel",
            price_text="CA$ 240",
            price_value=240,
        )

        summary = SummaryAgent().run(criteria, [offer], "https://example.test/search")

        self.assertIn("Collected 1 listings", summary)
        self.assertIn("City Hotel — CA$ 240", summary)
        self.assertNotIn("breakfast", summary.casefold())

    def test_saved_reports_can_be_read_back(self):
        criteria = SearchCriteria(
            location="Toronto",
            check_in=date(2026, 12, 10),
            check_out=date(2026, 12, 12),
            adults=2,
        )
        offer = HotelOffer(name="City Hotel", url="https://example.test/hotel")
        result = SimpleNamespace(
            criteria=criteria,
            offers=[offer],
            summary="Collected 1 listing.",
            final_url="https://example.test/search",
            search_url="https://example.test/search",
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            database = os.path.join(temp_dir, "reports.sqlite3")
            with patch.dict(os.environ, {"REPORT_DB_PATH": database}):
                report_id = save_report(result)
                reports = get_recent_reports()

        self.assertEqual(reports[0]["id"], report_id)
        self.assertEqual(reports[0]["offers"][0], asdict(offer))

    def test_persisted_email_setting_is_read_back(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            database = os.path.join(temp_dir, "settings.sqlite3")
            with patch.dict(os.environ, {"REPORT_DB_PATH": database}):
                set_setting("report_to_email", "recipient@example.test")
                recipient = get_setting("report_to_email")

        self.assertEqual(recipient, "recipient@example.test")

    def test_scheduler_settings_load_daily_timezone_and_email(self):
        configured = {
            "BROWSERBASE_API_KEY": "test-browser-key",
            "WATCH_LOCATION": "Toronto, Ontario, Canada",
            "WATCH_CHECK_IN": "2026-12-10",
            "WATCH_CHECK_OUT": "2026-12-12",
            "WATCH_ADULTS": "2",
            "DAILY_RUN_TIME": "09:30",
            "SCHEDULE_TIMEZONE": "America/Toronto",
            "SMTP_HOST": "smtp.example.test",
            "SMTP_PORT": "587",
            "SMTP_USERNAME": "sender",
            "SMTP_PASSWORD": "test-password",
            "REPORT_FROM_EMAIL": "sender@example.com",
            "REPORT_TO_EMAIL": "recipient@example.com",
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            configured["REPORT_DB_PATH"] = os.path.join(temp_dir, "settings.sqlite3")
            with patch.dict(os.environ, configured, clear=True):
                settings = load_settings()

        self.assertEqual(settings.daily_time, "09:30")
        self.assertEqual(settings.timezone.key, "America/Toronto")
        self.assertEqual(settings.email_to, "recipient@example.com")

    def test_scheduler_settings_default_to_rolling_dates_and_saved_time(self):
        configured = {
            "BROWSERBASE_API_KEY": "test-browser-key",
            "WATCH_LOCATION": "Toronto, Ontario, Canada",
            "WATCH_CHECK_IN": "2026-12-10",
            "WATCH_CHECK_OUT": "2026-12-12",
            "SMTP_HOST": "smtp.example.test",
            "SMTP_PORT": "587",
            "SMTP_USERNAME": "sender",
            "SMTP_PASSWORD": "test-password",
            "REPORT_FROM_EMAIL": "sender@example.com",
            "REPORT_TO_EMAIL": "recipient@example.com",
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            configured["REPORT_DB_PATH"] = os.path.join(temp_dir, "settings.sqlite3")
            today = date.today()
            with patch.dict(os.environ, configured, clear=True):
                with patch(
                    "automation.get_setting",
                    side_effect=lambda key: "17:45" if key == "daily_run_time" else None,
                ):
                    settings = load_settings()

        self.assertEqual(settings.check_in, today + timedelta(days=1))
        self.assertEqual(settings.check_out, today + timedelta(days=3))
        self.assertEqual(settings.daily_time, "17:45")
        self.assertTrue(settings.rolling_dates)

        next_run = build_monitoring_criteria(settings, today=date(2026, 12, 8))
        self.assertEqual(next_run.check_in, date(2026, 12, 9))
        self.assertEqual(next_run.check_out, date(2026, 12, 11))

    def test_explicit_scheduler_dates_override_rolling_defaults_when_enabled(self):
        configured = {
            "BROWSERBASE_API_KEY": "test-browser-key",
            "WATCH_LOCATION": "Toronto, Ontario, Canada",
            "WATCH_CHECK_IN": "2026-12-20",
            "WATCH_CHECK_OUT": "2026-12-22",
            "WATCH_USE_FIXED_DATES": "true",
            "DAILY_RUN_TIME": "09:00",
            "SMTP_HOST": "smtp.example.test",
            "SMTP_PORT": "587",
            "SMTP_USERNAME": "sender",
            "SMTP_PASSWORD": "test-password",
            "REPORT_FROM_EMAIL": "sender@example.com",
            "REPORT_TO_EMAIL": "recipient@example.com",
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            configured["REPORT_DB_PATH"] = os.path.join(temp_dir, "settings.sqlite3")
            with patch.dict(os.environ, configured, clear=True):
                settings = load_settings()

        self.assertEqual(settings.check_in, date(2026, 12, 20))
        self.assertEqual(settings.check_out, date(2026, 12, 22))
        self.assertFalse(settings.rolling_dates)

    def test_in_app_daily_scheduler_starts_idempotently_and_can_stop(self):
        class FakeJob:
            next_run_time = "next-run"

        class FakeScheduler:
            instances = []

            def __init__(self, timezone):
                self.timezone = timezone
                self.running = False
                self.jobs = {}
                self.start_calls = 0
                self.__class__.instances.append(self)

            def add_job(self, func, **kwargs):
                self.jobs[kwargs["id"]] = FakeJob()

            def start(self):
                self.running = True
                self.start_calls += 1

            def get_job(self, job_id):
                return self.jobs.get(job_id)

            def modify_job(self, job_id, **kwargs):
                self.jobs[job_id] = FakeJob()
                return self.jobs[job_id]

            def reschedule_job(self, job_id, trigger):
                self.trigger = trigger
                self.jobs[job_id] = FakeJob()
                return self.jobs[job_id]

            def shutdown(self, wait=False):
                self.running = False

        settings = SimpleNamespace(
            daily_time="09:30",
            timezone="America/Toronto",
        )
        service = DailySchedulerService()
        with patch("scheduler_service.BackgroundScheduler", FakeScheduler):
            first = service.start(settings)
            changed_settings = SimpleNamespace(
                daily_time="17:45",
                timezone="America/Toronto",
            )
            second = service.start(changed_settings)
            service.stop()

        self.assertTrue(first["running"])
        self.assertEqual(first["next_run"], "next-run")
        self.assertTrue(second["running"])
        self.assertEqual(len(FakeScheduler.instances), 1)
        self.assertEqual(FakeScheduler.instances[0].start_calls, 1)
        self.assertEqual(
            str(
                next(
                    field
                    for field in FakeScheduler.instances[0].trigger.fields
                    if field.name == "hour"
                )
            ),
            "17",
        )
        self.assertFalse(service.status()["running"])

    def test_in_app_scheduler_autostart_respects_pause_setting(self):
        service = DailySchedulerService()
        with patch("scheduler_service.get_setting", return_value="false"), patch(
            "scheduler_service.load_settings", side_effect=AssertionError("must remain paused")
        ):
            status = service.start_if_enabled()

        self.assertFalse(status["running"])
        self.assertIsNone(status["error"])

    def test_local_coordinator_returns_only_allowlisted_json_action(self):
        response_body = json.dumps(
            {
                "message": {
                    "content": json.dumps(
                        {
                            "action": "retry_fetch",
                            "sort_by": "Lowest listed price",
                            "rationale": "No listings were detected, so retry once.",
                        }
                    )
                }
            }
        ).encode()

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return response_body

        with patch("hotel_agents.urllib.request.urlopen", return_value=FakeResponse()) as urlopen:
            decision = LocalDecisionAgent().decide(
                "Find hotels",
                ["retry_fetch", "summarize"],
                {"raw_listing_count": 0},
            )

        self.assertEqual(decision.action, "retry_fetch")
        self.assertEqual(decision.sort_by, "Lowest listed price")
        sent_request = urlopen.call_args.args[0]
        self.assertIsInstance(sent_request, Request)
        payload = json.loads(sent_request.data)
        self.assertEqual(
            payload["format"]["properties"]["action"]["enum"],
            ["retry_fetch", "summarize"],
        )

    def test_local_coordinator_rejects_action_outside_allowlist(self):
        response_body = json.dumps(
            {
                "message": {
                    "content": json.dumps(
                        {
                            "action": "send_payment",
                            "sort_by": "Kayak order",
                            "rationale": "Invalid action.",
                        }
                    )
                }
            }
        ).encode()

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return response_body

        with patch("hotel_agents.urllib.request.urlopen", return_value=FakeResponse()):
            with self.assertRaisesRegex(RuntimeError, "not allowed"):
                LocalDecisionAgent().decide("Find hotels", ["summarize"], {})

    def test_crew_reasons_about_empty_observation_and_retries_once(self):
        class FakeCoordinator:
            model = "test-local-model"

            def __init__(self):
                self.actions = iter(
                    [
                        AgentDecision("resolve_destination", "Kayak order", "Need a search URL."),
                        AgentDecision("fetch_listings", "Kayak order", "Collect current listings."),
                        AgentDecision("retry_fetch", "Lowest listed price", "No cards were returned; retry once."),
                        AgentDecision("analyze_offers", "Lowest listed price", "Listings are available."),
                        AgentDecision("rank_offers", "Lowest listed price", "The user wants a price-focused shortlist."),
                        AgentDecision("summarize", "Lowest listed price", "Summarize verified offers."),
                        AgentDecision("finish", "Lowest listed price", "The report is complete."),
                    ]
                )
                self.observations = []

            def decide(self, goal, available_actions, observation):
                self.observations.append((available_actions, observation.copy()))
                decision = next(self.actions)
                if decision.action not in available_actions:
                    raise AssertionError(f"Not allowed: {decision.action} in {available_actions}")
                return decision

        coordinator = FakeCoordinator()
        crew = HotelResearchCrew(decision_agent=coordinator)
        crew.destination_agent.run = lambda _criteria: "https://example.test/search"
        fetched_pages = iter(
            [
                {"offers": [], "final_url": "https://example.test/search"},
                {
                    "offers": [
                        {
                            "name": "City Hotel",
                            "url": "https://example.test/hotel",
                            "price": "$125",
                            "rating": "8.7 Very good",
                        }
                    ],
                    "final_url": "https://example.test/search",
                },
            ]
        )
        crew.availability_agent.run = lambda _url, *_args: next(fetched_pages)

        result = crew.run(
            SearchCriteria("Toronto", date(2026, 12, 10), date(2026, 12, 12), 2),
            "Prefer lower prices",
        )

        self.assertEqual(len(result.offers), 1)
        self.assertEqual(result.ranking_choice, "Lowest listed price")
        self.assertEqual(result.coordinator_model, "test-local-model")
        self.assertEqual(
            [entry["action"] for entry in result.decision_trace or []],
            [
                "resolve_destination",
                "fetch_listings",
                "retry_fetch",
                "analyze_offers",
                "rank_offers",
                "summarize",
                "finish",
            ],
        )
        self.assertTrue(coordinator.observations[2][1]["retried_fetch"] is False)
        self.assertEqual(coordinator.observations[2][1]["raw_listing_count"], 0)

    def test_destination_lookup_requires_full_city_region_country_match(self):
        options = [
            {
                "id": "11592_city_Toronto-Ontario-Canada",
                "label": "Toronto, Ontario, Canada",
            },
            {
                "id": "123_city_Monze-Southern-Zambia",
                "label": "Monze, Southern, Zambia",
            },
        ]

        selected = _choose_city_option(options, "Toronto, Ontario, Canada")
        selected_without_commas = _choose_city_option(options, "Toronto Ontario Canada")

        self.assertEqual(selected["label"], "Toronto, Ontario, Canada")
        self.assertEqual(selected_without_commas["label"], "Toronto, Ontario, Canada")
        with self.assertRaisesRegex(ValueError, "exact city match"):
            _choose_city_option(options, "Zambia Toronto")

    def test_destination_lookup_rejects_ambiguous_city_only(self):
        options = [
            {"id": "1_city_Toronto-Ontario-Canada", "label": "Toronto, Ontario, Canada"},
            {"id": "2_city_Toronto-Ohio-United-States", "label": "Toronto, Ohio, United States"},
        ]

        with self.assertRaisesRegex(ValueError, "matches several cities"):
            _choose_city_option(options, "Toronto")

    def test_search_date_adjustment_preserves_kayak_selected_partner_city(self):
        submitted = (
            "https://www.booking.com/searchresults.html?city=-574890"
            "&checkin=2026-12-03&checkout=2026-12-04&group_adults=2"
        )

        adjusted = _apply_dates_and_adults(
            submitted, date(2026, 12, 10), date(2026, 12, 12), 3
        )

        self.assertIn("city=-574890", adjusted)
        self.assertIn("checkin=2026-12-10", adjusted)
        self.assertIn("checkout=2026-12-12", adjusted)
        self.assertIn("group_adults=3", adjusted)

    def test_page_destination_check_rejects_wrong_city_results(self):
        self.assertTrue(
            _page_matches_destination(
                "Toronto, Ontario, Canada",
                "Booking.com: Hotels in Toronto",
                "Toronto, Ontario, Canada",
            )
        )
        self.assertFalse(
            _page_matches_destination(
                "Toronto, Ontario, Canada",
                "Monze, Southern, Zambia, 12/10 – 12/12",
                "Toronto hotel deals were also searched recently; no supported listings",
            )
        )


if __name__ == "__main__":
    unittest.main()
