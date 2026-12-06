from __future__ import annotations

import csv
import os
from datetime import date, datetime, timedelta
from io import StringIO

import streamlit as st
from dotenv import load_dotenv
from email_validator import EmailNotValidError, validate_email

from hotel_agents import HotelResearchCrew, LocalDecisionAgent, SearchCriteria
from report_store import get_recent_reports, get_setting, set_setting
from scheduler_service import daily_scheduler

load_dotenv()
schedule_status = daily_scheduler.start_if_enabled()

st.set_page_config(
    page_title="StayScout | Hotel Research",
    page_icon="🏨",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
            :root { color-scheme: light; }
            .stApp, [data-testid="stAppViewContainer"] {
                background: #f5f7fb;
                color: #172b3a !important;
            }
      .block-container { max-width: 1180px; padding-top: 2rem; padding-bottom: 3rem; }
      .hero { padding: 1.65rem 1.8rem; border-radius: 20px; color: white;
        background: linear-gradient(120deg, #10243a 0%, #145c70 58%, #1c8b83 100%);
        margin-bottom: 1.25rem; }
            [data-testid="stAppViewContainer"] section.hero,
            [data-testid="stAppViewContainer"] section.hero * {
                color: #fff !important;
                -webkit-text-fill-color: #fff !important;
            }
            [data-testid="stAppViewContainer"] section.hero p {
                color: #e6f4f3 !important;
                -webkit-text-fill-color: #e6f4f3 !important;
            }
            [data-testid="stAppViewContainer"] section.hero a,
            [data-testid="stAppViewContainer"] section.hero a:visited {
                color: #fff !important;
                -webkit-text-fill-color: #fff !important;
                text-decoration: underline;
            }
            [data-testid="stHeader"] {
                background: #f5f7fb !important;
            }
            [data-testid="stHeader"] :is(button, span, p, svg) {
                color: #172b3a !important;
                fill: #172b3a !important;
            }
            [data-testid="stHeader"] button {
                background: #fff !important;
                border: 1px solid #dce4ee !important;
            }
      .hero h1 { font-size: 2.45rem; line-height: 1.15; margin: 0 0 .45rem; }
      .hero p { color: #d7eff2; font-size: 1.02rem; margin: 0; }
      .subtle { color: #617185; }
            [data-testid="stAppViewContainer"] :is(p, label, h1, h2, h3, span, small),
            [data-testid="stSidebar"] :is(p, label, h1, h2, h3, span, small) {
                color: #172b3a !important;
            }
            [data-testid="stAppViewContainer"] p,
            [data-testid="stAppViewContainer"] label,
            [data-testid="stAppViewContainer"] h1,
            [data-testid="stAppViewContainer"] h2,
            [data-testid="stAppViewContainer"] h3,
            [data-testid="stWidgetLabel"] p,
            [data-testid="stCaptionContainer"] p,
            [data-testid="stMarkdownContainer"] p {
                color: #172b3a;
            }
            [data-testid="stAppViewContainer"] .hero h1 { color: #fff !important; }
            [data-testid="stAppViewContainer"] .hero p { color: #d7eff2 !important; }
            [data-testid="stSidebar"] {
                background: #fff;
                color: #172b3a !important;
            }
            [data-testid="stSidebar"] p,
            [data-testid="stSidebar"] label,
            [data-testid="stSidebar"] h1,
            [data-testid="stSidebar"] h2,
            [data-testid="stSidebar"] h3 {
                color: #172b3a !important;
            }
            input, textarea,
            [data-baseweb="select"] > div,
            [data-baseweb="input"] > div,
            [data-baseweb="textarea"] > div {
                color: #172b3a !important;
                background-color: #fff !important;
                -webkit-text-fill-color: #172b3a !important;
            }
            [data-baseweb="select"] *,
            [data-baseweb="popover"] [role="listbox"],
            [data-baseweb="popover"] [data-baseweb="menu"],
            [data-baseweb="popover"] [role="option"],
            [data-baseweb="popover"] [role="option"] > div {
            background-color: #fff !important;
            color: #172b3a !important;
            -webkit-text-fill-color: #172b3a !important;
            }

            [data-baseweb="popover"] [role="option"]:hover,
            [data-baseweb="popover"] [role="option"][aria-selected="true"] {
            background-color: #e7f3f1 !important;
            color: #172b3a !important;
            }
            [data-baseweb="popover"] *,
            [role="listbox"] *,
            [role="option"] {
                color: #172b3a !important;
            }
            [data-testid="stDateInput"] [data-baseweb="popover"],
            [data-testid="stDateInput"] [data-baseweb="calendar"],
            [data-testid="stDateInput"] [role="grid"],
            [data-baseweb="popover"],
            [data-baseweb="popover"] > div,
            [data-baseweb="popover"] [data-baseweb="calendar"] {
                background: #fff !important;
                color: #172b3a !important;
            }
            [data-testid="stDateInput"] [data-baseweb="calendar"] *,
            [data-testid="stDateInput"] [role="grid"] *,
            [data-baseweb="popover"] [data-baseweb="calendar"] * {
                color: #172b3a !important;
            }
            [data-baseweb="calendar"] * {
                background-color: #fff !important;
                color: #172b3a !important;
            }
            [data-baseweb="calendar"] [role="gridcell"]::after {
                background: transparent !important;
                border-color: transparent !important;
            }
            [data-baseweb="calendar"] [role="gridcell"]:focus::after,
            [data-baseweb="calendar"] [role="gridcell"]:focus-visible::after {
                background: #e7f3f1 !important;
                border: 2px solid #087c72 !important;
            }
            [data-baseweb="calendar"] [role="gridcell"]:focus > div,
            [data-baseweb="calendar"] [role="gridcell"]:focus-visible > div {
                color: #172b3a !important;
                background: transparent !important;
            }
            [data-baseweb="calendar"] [role="gridcell"][aria-label^="Selected"]::after {
                background: #087c72 !important;
                border: 2px solid #087c72 !important;
            }
            [data-baseweb="calendar"] [role="gridcell"][aria-label^="Selected"] > div {
                color: #fff !important;
                background: transparent !important;
            }
            [data-testid="stDateInput"] [aria-selected="true"],
            [data-baseweb="calendar"] [aria-selected="true"] {
                color: #fff !important;
                background: #087c72 !important;
            }
            [data-testid="stDateInput"] button:disabled,
            [data-baseweb="calendar"] button:disabled {
                color: #7b8794 !important;
                opacity: 1 !important;
            }
            [data-testid="stForm"] {
                background: #fff;
                border-color: #dce4ee;
            }
            [data-testid="stVerticalBlockBorderWrapper"] {
                background: #fff !important;
                border: 1px solid #dce4ee !important;
                border-radius: 14px !important;
            }
            [data-testid="stVerticalBlockBorderWrapper"] > div,
            [data-testid="stVerticalBlockBorderWrapper"] [data-testid="stMarkdownContainer"],
            [data-testid="stVerticalBlockBorderWrapper"] [data-testid="stCaptionContainer"] {
                background: #fff !important;
                color: #172b3a !important;
            }
            [data-testid="stVerticalBlockBorderWrapper"] :is(p, span, strong, em, small, div) {
                color: #172b3a !important;
                -webkit-text-fill-color: #172b3a !important;
            }
            [data-testid="stVerticalBlockBorderWrapper"] a,
            [data-testid="stVerticalBlockBorderWrapper"] a:visited {
                color: #087c72 !important;
                -webkit-text-fill-color: #087c72 !important;
                font-weight: 700;
            }
            a { color: #087c72 !important; }
            [data-testid="stLinkButton"] a,
            [data-testid="stLinkButton"] a:visited,
            [data-testid="stLinkButton"] a:hover,
            a[data-testid="stBaseLinkButton"] {
                color: #fff !important;
                background: #087c72 !important;
                border: 1px solid #087c72 !important;
            }
            [data-testid="stLinkButton"] a *,
            a[data-testid="stBaseLinkButton"] * {
                color: #fff !important;
            }
            button[kind="secondary"] {
                color: #172b3a !important;
                background-color: #fff !important;
                border-color: #cbd6e2 !important;
            }
            button[kind="primary"] {
                color: #fff !important;
                background-color: #087c72 !important;
            }
            [data-testid="stAppViewContainer"] button[kind="primary"] :is(span, p) {
                color: #fff !important;
            }
      div[data-testid="stMetric"] { background: white; border: 1px solid #e6ebf2;
        padding: .8rem 1rem; border-radius: 14px; }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    """
    <section class="hero">
      <h1>StayScout</h1>
      <p>Four focused agents. Live hotel listings.</p>
    </section>
    """,
    unsafe_allow_html=True,
)

with st.sidebar:
    st.header("Search preferences")
    browserbase_api_key = st.text_input(
        "Browserbase API key",
        value="",
        type="password",
        help=(
            "Used to open Kayak's destination suggestions and live search results. "
            "Leave blank to use BROWSERBASE_API_KEY from .env."
        ),
    )
    if browserbase_api_key.strip():
        os.environ["BROWSERBASE_API_KEY"] = browserbase_api_key.strip()
    effective_browserbase_key = (
        browserbase_api_key.strip() or os.environ.get("BROWSERBASE_API_KEY", "")
    )

    st.subheader("Daily email report")
    saved_recipient = get_setting("report_to_email") or os.environ.get(
        "REPORT_TO_EMAIL", ""
    )
    recipient_input = st.text_input(
        "Report recipient email",
        value=saved_recipient,
        placeholder="you@example.com",
        help="The daily scheduler sends report summaries to this address.",
    )
    if st.button("Save recipient", use_container_width=True):
        try:
            normalized_recipient = validate_email(
                recipient_input.strip(), check_deliverability=False
            ).normalized
        except EmailNotValidError as exc:
            st.error(f"Enter a valid email address: {exc}")
        else:
            set_setting("report_to_email", normalized_recipient)
            schedule_status = daily_scheduler.start_if_enabled()
            st.success(f"Daily reports will be sent to {normalized_recipient}.")

    st.subheader("Daily hotel monitor")
    saved_run_time = get_setting("daily_run_time") or os.environ.get(
        "DAILY_RUN_TIME", "09:00"
    )
    try:
        default_run_time = datetime.strptime(saved_run_time, "%H:%M").time()
    except ValueError:
        default_run_time = datetime.strptime("09:00", "%H:%M").time()
    selected_run_time = st.time_input(
        "Run every day at",
        value=default_run_time,
        help="Uses your computer's local timezone unless SCHEDULE_TIMEZONE is set.",
    )
    if st.button("Save schedule time", use_container_width=True):
        set_setting("daily_run_time", selected_run_time.strftime("%H:%M"))
        schedule_status = daily_scheduler.start_if_enabled()
        st.success(f"Daily run time saved: {selected_run_time.strftime('%I:%M %p')}.")
        if schedule_status.get("running"):
            st.rerun()
        elif schedule_status.get("error"):
            st.warning(schedule_status["error"])

    schedule_status = daily_scheduler.status() if schedule_status.get("running") else schedule_status
    if schedule_status.get("running"):
        next_run = schedule_status.get("next_run")
        next_run_text = next_run.astimezone().strftime("%b %d at %I:%M %p %Z") if next_run else "scheduled"
        st.success(f"Daily collection is on. Next run: {next_run_text}.")
        if st.button("Pause daily monitor", use_container_width=True):
            daily_scheduler.stop()
            set_setting("daily_scheduler_enabled", "false")
            st.rerun()
    else:
        if schedule_status.get("error"):
            st.warning(f"Daily monitor is not configured: {schedule_status['error']}")
        else:
            st.info("Daily monitor is paused.")
        if st.button("Start daily monitor", type="primary", use_container_width=True):
            set_setting("daily_scheduler_enabled", "true")
            schedule_status = daily_scheduler.start_if_enabled()
            if schedule_status.get("running"):
                st.rerun()
            st.error(
                "Could not start the daily monitor. Check the required .env settings "
                "and saved recipient, then try again."
            )
    st.caption(
        "The daily scheduler runs inside StayScout; no separate OS scheduler setup is needed. "
        "Keep this app process running and the computer awake."
    )

    st.divider()
    decision_agent = LocalDecisionAgent()
    st.caption(
        f"Agent coordinator: local Ollama model {decision_agent.model}. "
    )

with st.form("hotel_search", border=True):
    st.subheader("Plan your stay")
    location_col, adults_col = st.columns([3, 1])
    with location_col:
        location = st.text_input(
            "Destination", placeholder="e.g. Toronto, Ontario, Canada"
        )
    with adults_col:
        adults = st.number_input("Adults", min_value=1, max_value=10, value=2, step=1)

    date_col1, date_col2 = st.columns(2)
    with date_col1:
        check_in = st.date_input("Check-in", value=date.today() + timedelta(days=1))
    with date_col2:
        check_out = st.date_input("Check-out", value=date.today() + timedelta(days=2))
    priority = st.text_input(
        "What should the agents prioritize?",
        value="Find well-reviewed options; prefer lower prices when ratings are similar.",
        help="The local coordinator uses this goal when choosing whether and how to rank offers.",
    )

    submitted = st.form_submit_button(
        "Search live hotel listings", type="primary", use_container_width=True
    )

st.caption(
    "Search results and prices are supplied by the travel provider and can change. "
)

if submitted:
    if not location.strip():
        st.error("Enter a destination to search.")
    elif not effective_browserbase_key:
        st.error("Enter your Browserbase API key in the sidebar first.")
    elif check_out <= check_in:
        st.error("Check-out must be after check-in.")
    else:
        criteria = SearchCriteria(
            location=location.strip(),
            check_in=check_in,
            check_out=check_out,
            adults=int(adults),
        )
        workflow = HotelResearchCrew()
        model_ready, model_status = workflow.decision_agent.is_available()
        if not model_ready:
            st.error(
                f"The local AI coordinator is not ready: {model_status} "
                f"Start Ollama and make sure `{workflow.decision_agent.model}` is installed."
            )
            st.stop()
        progress = st.status(
            f"Local agent coordinator ({workflow.decision_agent.model}) is planning…",
            expanded=True,
        )
        try:
            result = workflow.run(
                criteria,
                priority,
                on_step=lambda event: progress.write(
                    f"Step {event['step']}: **{event['action']}** — "
                    f"{event['rationale']} _{event['observation']}_"
                ),
            )
            progress.update(label="Research complete", state="complete", expanded=False)
        except Exception as exc:
            progress.update(
                label="Search could not be completed", state="error", expanded=True
            )
            st.error(f"Search failed: {exc}")
            st.link_button("Open Kayak", "https://www.kayak.co.in/hotels")
        else:
            page_data = {
                "final_url": result.final_url,
                "title": result.page_title,
                "message": result.page_message,
            }
            offers = result.offers
            st.markdown(f"### Live results for {criteria.description}")
            st.caption(f"Agent-selected ranking: {result.ranking_choice}")
            with st.container(border=True):
                st.subheader("Research summary")
                st.markdown(result.summary)
                st.caption(
                    "The summary is assembled from verified listing fields. "
                )
            with st.expander("Agent decision log", expanded=False):
                for event in result.decision_trace or []:
                    st.markdown(
                        f"**Step {event['step']} · {event['action']}** — "
                        f"{event['rationale']}  \n_{event['observation']}_"
                    )
            st.link_button(
                "Open full results on the provider site",
                page_data.get("final_url") or result.search_url,
            )

            if offers:
                metric_col1, metric_col2, metric_col3 = st.columns(3)
                metric_col1.metric("Hotels found", len(offers))
                metric_col2.metric("Stay length", f"{criteria.nights} nights")
                metric_col3.metric("Travelers", f"{criteria.adults} adults")

                for index, offer in enumerate(offers, start=1):
                    with st.container(border=True):
                        title = f"{index}. {offer.name}"
                        if offer.url:
                            st.markdown(f"**[{title}]({offer.url})**")
                        else:
                            st.markdown(f"**{title}**")

                        facts = []
                        if offer.price_text:
                            facts.append(f"💰 **{offer.price_text}**")
                        if offer.rating_text:
                            facts.append(f"⭐ {offer.rating_text}")
                        if offer.location_text:
                            facts.append(f"📍 {offer.location_text}")
                        if offer.details:
                            facts.append(offer.details)
                        st.markdown(
                            "  ·  ".join(facts)
                            if facts
                            else "No rate or rating was shown in the listing card."
                        )
                        if offer.source:
                            st.caption(f"Source: {offer.source}")

                csv_rows = [
                    {
                        "Hotel": offer.name,
                        "Displayed price": offer.price_text,
                        "Rating": offer.rating_text,
                        "Location": offer.location_text,
                        "Details": offer.details,
                        "Listing URL": offer.url,
                        "Source": offer.source,
                    }
                    for offer in offers
                ]
                csv_buffer = StringIO()
                writer = csv.DictWriter(csv_buffer, fieldnames=csv_rows[0].keys())
                writer.writeheader()
                writer.writerows(csv_rows)
                st.download_button(
                    "Download comparison as CSV",
                    csv_buffer.getvalue().encode("utf-8"),
                    file_name="stayscout-hotel-comparison.csv",
                    mime="text/csv",
                )
            else:
                st.info(
                    page_data.get("message")
                    or "No hotel listings were detected on the provider page."
                )
                st.caption(f"Page: {page_data.get('title', 'Hotel results')}")

st.divider()
with st.expander("Recent automated reports", expanded=False):
    recent_reports = get_recent_reports(limit=5)
    if not recent_reports:
        st.caption("No scheduled reports have been collected yet.")
    else:
        for report in recent_reports:
            created_at = report["created_at"].replace("T", " ").replace("+00:00", " UTC")
            st.markdown(
                f"**{report['location']}** — {created_at} — "
                f"{report['listing_count']} listing(s)"
            )
            st.text(report["summary"])
            st.link_button(
                "Open provider search",
                report["search_url"],
            )
            st.divider()

st.markdown(
    """
    <div class="subtle">
    <b>How the research crew works</b><br>
    Local AI coordinator observes results and chooses the next permitted specialist action.<br>
    Destination specialist → Availability researcher → Offer analyst → Recommendation specialist → Digest writer.<br>
    Hotel facts are extracted from provider cards; the AI decides workflow actions.
    </div>
    """,
    unsafe_allow_html=True,
)
