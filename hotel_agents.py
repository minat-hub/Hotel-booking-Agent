"""Hotel specialist agents and a bounded local-LLM tool-selection loop."""

from __future__ import annotations

import re
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable

from browserbase import fetch_hotel_results
from kayak import resolve_kayak_hotel_url


@dataclass(frozen=True)
class SearchCriteria:
    location: str
    check_in: date
    check_out: date
    adults: int

    @property
    def nights(self) -> int:
        return (self.check_out - self.check_in).days

    @property
    def description(self) -> str:
        return (
            f"{self.location}, {self.check_in:%b %d}–{self.check_out:%b %d} "
            f"({self.nights} nights, {self.adults} adults)"
        )


@dataclass
class HotelOffer:
    name: str
    url: str
    price_text: str = ""
    rating_text: str = ""
    location_text: str = ""
    details: str = ""
    image_url: str = ""
    source: str = ""
    price_value: float | None = None
    currency: str | None = None


@dataclass
class SearchResult:
    criteria: SearchCriteria
    search_url: str
    final_url: str
    page_title: str
    offers: list[HotelOffer]
    page_message: str = ""
    summary: str = ""
    decision_trace: list[dict[str, str]] | None = None
    ranking_choice: str = "Kayak order"
    coordinator_model: str = ""


@dataclass(frozen=True)
class AgentDecision:
    action: str
    sort_by: str
    rationale: str


class LocalDecisionAgent:
    """Ask a local Ollama model which permitted specialist tool should run next."""

    name = "Research coordinator"
    sorting_options = (
        "Kayak order",
        "Lowest listed price",
        "Highest guest rating",
    )

    def __init__(self) -> None:
        self.base_url = os.environ.get(
            "OLLAMA_BASE_URL", "http://127.0.0.1:11434"
        ).rstrip("/")
        self.model = os.environ.get("OLLAMA_MODEL", "qwen2.5:3b")

    def is_available(self) -> tuple[bool, str]:
        """Report whether the local Ollama server has the configured model."""
        request = urllib.request.Request(f"{self.base_url}/api/tags", method="GET")
        try:
            with urllib.request.urlopen(request, timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (OSError, urllib.error.URLError, json.JSONDecodeError):
            return False, "Ollama is not responding at " + self.base_url

        installed = {
            str(model.get("name", ""))
            for model in payload.get("models", [])
            if isinstance(model, dict)
        }
        short_model = self.model.split(":", maxsplit=1)[0]
        if self.model not in installed and not any(
            item.split(":", maxsplit=1)[0] == short_model for item in installed
        ):
            return False, f"Model {self.model!r} is not pulled in Ollama yet."
        return True, f"Local model ready: {self.model}"

    def decide(
        self,
        goal: str,
        available_actions: list[str],
        observation: dict[str, Any],
    ) -> AgentDecision:
        """Choose a single next action from the supplied allowlist."""
        schema = {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": available_actions},
                "sort_by": {"type": "string", "enum": list(self.sorting_options)},
                "rationale": {"type": "string"},
            },
            "required": ["action", "sort_by", "rationale"],
            "additionalProperties": False,
        }
        user_content = json.dumps(
            {
                "user_goal": goal,
                "allowed_actions": available_actions,
                "current_observation": observation,
                "sorting_options": self.sorting_options,
                "instructions": (
                    "Select exactly one useful next action from allowed_actions. "
                    "Use the observation and the user's goal. Never invent listing "
                    "facts. Choose sort_by to match the user's preference. "
                    "Rationale must be one short sentence, not private chain of thought."
                ),
            },
            ensure_ascii=False,
        )
        body = json.dumps(
            {
                "model": self.model,
                "stream": False,
                "format": schema,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You coordinate a hotel-research team. You may only choose "
                            "the next action from the supplied allowlist. Return the "
                            "requested structured JSON object."
                        ),
                    },
                    {"role": "user", "content": user_content},
                ],
                "options": {"temperature": 0, "num_predict": 128},
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/api/chat",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                payload = json.loads(response.read().decode("utf-8"))
            content = payload.get("message", {}).get("content", "")
            decision_payload = json.loads(content)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise RuntimeError(
                    f"Ollama could not find model {self.model!r}. Pull it with "
                    f"`ollama pull {self.model}`."
                ) from exc
            raise RuntimeError(f"Ollama request failed with HTTP {exc.code}.") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise RuntimeError(
                "The local Ollama model did not respond. Ensure Ollama is running "
                "and the configured model is available."
            ) from exc
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise RuntimeError(
                "Ollama returned an invalid action response; retry the search."
            ) from exc

        action = decision_payload.get("action")
        sort_by = decision_payload.get("sort_by", "Kayak order")
        rationale = str(decision_payload.get("rationale", "")).strip()
        if action not in available_actions:
            raise RuntimeError("The coordinator selected an action that is not allowed.")
        if sort_by not in self.sorting_options:
            sort_by = "Kayak order"
        if not rationale:
            rationale = "Selected the next permitted action from the current observation."
        return AgentDecision(action=action, sort_by=sort_by, rationale=rationale)


class DestinationAgent:
    """Resolves a destination with Kayak's autocomplete, not guessed IDs."""

    name = "Destination specialist"

    def run(self, criteria: SearchCriteria) -> str:
        return resolve_kayak_hotel_url(
            criteria.location,
            criteria.check_in.isoformat(),
            criteria.check_out.isoformat(),
            criteria.adults,
        )


class AvailabilityAgent:
    """Loads the live search page and extracts visible hotel cards."""

    name = "Availability researcher"

    def run(
        self, search_url: str, expected_location: str | None = None
    ) -> dict[str, Any]:
        return fetch_hotel_results(search_url, expected_location)


class OfferAnalysisAgent:
    """Normalizes visible prices/ratings and removes duplicate cards."""

    name = "Offer analyst"

    _price_pattern = re.compile(
        r"(?P<currency>CA\$|C\$|US\$|A\$|£|€|\$|₹|¥)?\s*"
        r"(?P<amount>\d[\d,]*(?:\.\d{1,2})?)"
    )

    def _parse_price(self, text: str) -> tuple[str | None, float | None]:
        match = self._price_pattern.search(text)
        if not match:
            return None, None
        amount_text = match.group("amount").replace(",", "")
        try:
            amount = float(amount_text)
        except ValueError:
            return None, None
        return match.group("currency"), amount

    def run(self, raw_offers: list[dict[str, Any]]) -> list[HotelOffer]:
        offers: list[HotelOffer] = []
        seen: set[tuple[str, str]] = set()
        for raw in raw_offers:
            name = str(raw.get("name", "")).strip()
            url = str(raw.get("url", "")).strip()
            if not name:
                continue
            key = (name.casefold(), url)
            if key in seen:
                continue
            seen.add(key)
            price_text = str(raw.get("price", "")).strip()
            currency, price_value = self._parse_price(price_text)
            offers.append(
                HotelOffer(
                    name=name,
                    url=url,
                    price_text=price_text,
                    rating_text=str(raw.get("rating", "")).strip(),
                    location_text=str(raw.get("location", "")).strip(),
                    details=str(raw.get("details", "")).strip(),
                    image_url=str(raw.get("image", "")).strip(),
                    source=str(raw.get("source", "")).strip(),
                    price_value=price_value,
                    currency=currency,
                )
            )
        return offers


class RecommendationAgent:
    """Ranks offers transparently using a user-selected sorting rule."""

    name = "Recommendation specialist"

    def run(self, offers: list[HotelOffer], sort_by: str) -> list[HotelOffer]:
        if sort_by == "Lowest listed price":
            return sorted(
                offers,
                key=lambda offer: (
                    offer.price_value is None,
                    offer.price_value if offer.price_value is not None else float("inf"),
                ),
            )
        if sort_by == "Highest guest rating":
            return sorted(
                offers,
                key=lambda offer: (
                    not bool(offer.rating_text),
                    -self._rating_value(offer.rating_text)
                    if offer.rating_text
                    else 0,
                ),
            )
        return offers

    @staticmethod
    def _rating_value(rating: str) -> float:
        match = re.search(r"\d+(?:\.\d+)?", rating)
        return float(match.group()) if match else -1.0


class SummaryAgent:
    """Creates a factual, deterministic digest from extracted hotel offers. This is not a generative summary; it does not invent listing facts."""

    name = "Daily digest writer"

    def run(
        self,
        criteria: SearchCriteria,
        offers: list[HotelOffer],
        search_url: str,
    ) -> str:
        lines = [f"StayScout hotel report: {criteria.description}"]
        if not offers:
            lines.append("No hotel cards could be extracted for this search.")
            lines.append(f"Search: {search_url}")
            return "\n".join(lines)

        priced = [offer for offer in offers if offer.price_value is not None]
        if priced:
            lowest = min(priced, key=lambda offer: offer.price_value or float("inf"))
            lines.append(
                f"Collected {len(offers)} listings. Lowest displayed rate: "
                f"{lowest.name} — {lowest.price_text}."
            )
        else:
            lines.append(
                f"Collected {len(offers)} listings; no parseable displayed prices were found."
            )

        lines.append("\nListings:")
        for index, offer in enumerate(offers[:5], start=1):
            details = [offer.name]
            if offer.price_text:
                details.append(offer.price_text)
            if offer.rating_text:
                details.append(f"rating {offer.rating_text}")
            if offer.location_text:
                details.append(offer.location_text)
            lines.append(f"{index}. " + " | ".join(details))
            if offer.url:
                lines.append(f"   {offer.url}")
        lines.append(f"\nFull search: {search_url}")
        lines.append("Rates are provider-displayed and may change before booking.")
        return "\n".join(lines)


class HotelResearchCrew:
    """Run specialist tools under an allowlisted, local-LLM action loop."""

    max_actions = 8

    def __init__(self, decision_agent: LocalDecisionAgent | None = None) -> None:
        self.destination_agent = DestinationAgent()
        self.availability_agent = AvailabilityAgent()
        self.analysis_agent = OfferAnalysisAgent()
        self.recommendation_agent = RecommendationAgent()
        self.summary_agent = SummaryAgent()
        self.decision_agent = decision_agent or LocalDecisionAgent()

    def _available_actions(
        self,
        *,
        search_url: str,
        fetched: bool,
        analyzed: bool,
        ranked: bool,
        summarized: bool,
        raw_offers: list[dict[str, Any]],
        retry_count: int,
    ) -> list[str]:
        if not search_url:
            return ["resolve_destination"]
        if not fetched:
            return ["fetch_listings"]
        if not analyzed and raw_offers:
            return ["analyze_offers"]
        if not analyzed and not raw_offers and retry_count == 0:
            return ["retry_fetch", "summarize"]
        if not analyzed and not raw_offers:
            return ["summarize"]
        if not ranked and raw_offers and not summarized:
            return ["rank_offers", "summarize"]
        if not summarized:
            return ["summarize"]
        return ["finish"]

    def run(
        self,
        criteria: SearchCriteria,
        sort_by: str = "Find the best options",
        on_step: Callable[[dict[str, str]], None] | None = None,
    ) -> SearchResult:
        search_url = ""
        final_url = ""
        page_title = "Hotel search results"
        page_message = ""
        raw_offers: list[dict[str, Any]] = []
        offers: list[HotelOffer] = []
        fetched = False
        analyzed = False
        ranked = False
        summarized = False
        retry_count = 0
        chosen_sort = "Kayak order"
        summary = ""
        decision_trace: list[dict[str, str]] = []
        goal = (
            f"Research hotels for {criteria.description}. User priority: {sort_by}. "
            "Use only verified page data; select specialists as needed and provide a "
            "concise factual digest."
        )

        for step in range(1, self.max_actions + 1):
            allowed = self._available_actions(
                search_url=search_url,
                fetched=fetched,
                analyzed=analyzed,
                ranked=ranked,
                summarized=summarized,
                raw_offers=raw_offers,
                retry_count=retry_count,
            )
            observation = {
                "destination_resolved": bool(search_url),
                "page_fetched": fetched,
                "page_message": page_message,
                "raw_listing_count": len(raw_offers),
                "analyzed_listing_count": len(offers),
                "sample_listings": [
                    {
                        "name": item.get("name", ""),
                        "price": item.get("price", ""),
                        "rating": item.get("rating", ""),
                    }
                    for item in raw_offers[:5]
                ],
                "retried_fetch": retry_count > 0,
                "already_summarized": summarized,
            }
            decision = self.decision_agent.decide(goal, allowed, observation)
            if decision.action not in allowed:
                raise RuntimeError("Coordinator selected an unavailable specialist action.")

            if decision.action == "resolve_destination":
                search_url = self.destination_agent.run(criteria)
                detail = "Resolved a Kayak destination and built the search URL."
            elif decision.action in {"fetch_listings", "retry_fetch"}:
                page = self.availability_agent.run(search_url, criteria.location)
                raw_offers = list(page.get("offers", []))
                final_url = str(page.get("final_url", search_url))
                page_title = str(page.get("title", page_title))
                page_message = str(page.get("message", ""))
                fetched = True
                if decision.action == "retry_fetch":
                    retry_count += 1
                    detail = f"Retried the provider fetch; found {len(raw_offers)} listing cards."
                else:
                    detail = f"Fetched provider results; found {len(raw_offers)} listing cards."
            elif decision.action == "analyze_offers":
                offers = self.analysis_agent.run(raw_offers)
                analyzed = True
                detail = f"Normalized and deduplicated {len(offers)} offer cards."
            elif decision.action == "rank_offers":
                chosen_sort = decision.sort_by
                offers = self.recommendation_agent.run(offers, chosen_sort)
                ranked = True
                detail = f"Ranked the offers by {chosen_sort.lower()}."
            elif decision.action == "summarize":
                if not analyzed and raw_offers:
                    offers = self.analysis_agent.run(raw_offers)
                    analyzed = True
                summary = self.summary_agent.run(criteria, offers, search_url)
                summarized = True
                detail = "Created a factual summary from collected offers."
            else:  # finish
                detail = "The research objective is complete."

            trace_entry = {
                "step": str(step),
                "action": decision.action,
                "rationale": decision.rationale,
                "observation": detail,
            }
            decision_trace.append(trace_entry)
            if on_step:
                on_step(trace_entry)
            if decision.action == "finish":
                break

        if not summarized:
            raise RuntimeError(
                "The coordinator reached its action limit before finishing the report."
            )

        return SearchResult(
            criteria=criteria,
            search_url=search_url,
            final_url=final_url or search_url,
            page_title=page_title,
            offers=offers,
            page_message=page_message,
            summary=summary,
            decision_trace=decision_trace,
            ranking_choice=chosen_sort,
            coordinator_model=self.decision_agent.model,
        )
