"""Browserbase-backed page loading and hotel-card extraction."""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import urlparse

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright


def _get_cards(page: Any) -> list[dict[str, str]]:
    """Extract hotel cards from Kayak and supported booking-provider layouts."""
    return page.evaluate(
        """() => {
          const clean = (node) => (node?.innerText || '').replace(/\\s+/g, ' ').trim();
          const attr = (node, name) => node?.getAttribute(name) || '';
          const selectors = [
            '[data-testid="property-card"]',
            '[role="listitem"][aria-label$=", Property"]',
            '[data-testid="hotel-card"]',
            '[data-testid="result-card"]',
            '.S0Ps',
            '.GcAs'
          ];
          const cards = [...new Set(selectors.flatMap((selector) =>
            [...document.querySelectorAll(selector)]
          ))];
          return cards.map((card) => {
            const title = card.querySelector(
              '[data-testid="title"], [data-testid="hotel-name"], [itemprop="name"], .JT0b-big-name, .c9Hnq-big-name'
            );
            const titleLink = card.querySelector('a[data-testid="title-link"]')
              || card.querySelector('a[href*="/hotel/"]')
              || card.querySelector('a[href*="-details/"]')
              || title?.closest('a')
              || card.querySelector('a[href*="hotel"]');
            // Kayak's green compare row is the lowest displayed provider rate;
            // its primary price is used when no provider comparison is shown.
            const price = card.querySelector(
              '.Ptt7-greenPrice .Ptt7-price, .Ptt7-greenPrice, .zV27-price-section, .S0Ps-priceSection .zV27-price-section, .GcAs-primaryPriceSection .c-dB2-price, [data-testid="price-and-discounted-price"], [data-testid="price"], [itemprop="price"]'
            );
            const score = card.querySelector(
              '.c9kNN, .DOkx-rating-review-score, .c9Hnq-review-rating-resultinfo-wrapper, [data-testid="review-score"], [data-testid="review-score-value"], [itemprop="ratingValue"]'
            );
            const address = card.querySelector(
              '.upS4-big-name, [data-testid="address"], [data-testid="address-link"], [itemprop="address"]'
            );
            const distance = card.querySelector('[data-testid="distance"]');
            const notes = card.querySelector(
              '[data-testid="recommended-notes"], [data-testid="property-description"], .pQhf-amenities'
            );
            const image = card.querySelector('img');
            let name = clean(title) || clean(titleLink);
            if (!name) {
              name = (attr(card, 'aria-label') || '').replace(/,\\s*Property$/, '').trim();
            }
            const amenities = [...card.querySelectorAll('.oEVp')]
              .map(clean).filter(Boolean).slice(0, 4);
            const detailText = clean(notes) || amenities.join(', ');
            return {
              name,
              url: titleLink?.href || '',
              price: clean(price),
              rating: clean(score),
              location: [clean(address), clean(distance)].filter(Boolean).join(' · '),
              details: detailText,
              image: attr(image, 'src') || attr(image, 'data-src'),
              source: location.hostname.replace(/^www\\./, '')
            };
          }).filter((offer) => offer.name);
        }"""
    )


def _page_matches_destination(expected_location: str, title: str, body_text: str) -> bool:
    requested_city = re.findall(
        r"\w+", expected_location.split(",", maxsplit=1)[0].casefold()
    )
    # Provider titles normally include the searched destination. Prefer the title
    # so stale recommendations/navigation elsewhere on the page cannot mask a bad
    # city redirect (such as Toronto resolving to Monze).
    page_text = (title if title.strip() else body_text[:2_000]).casefold()
    page_tokens = re.findall(r"\w+", page_text)
    return bool(requested_city) and all(token in page_tokens for token in requested_city)


def fetch_hotel_results(
    url: str, expected_location: str | None = None
) -> dict[str, Any]:
    """Open a hotel search and return visible result cards plus page diagnostics."""
    api_key = os.environ.get("BROWSERBASE_API_KEY")
    if not api_key:
        raise RuntimeError("Set BROWSERBASE_API_KEY before opening the browser.")

    parsed_url = urlparse(url)
    if parsed_url.scheme != "https" or not parsed_url.hostname:
        raise ValueError("Only valid HTTPS search URLs can be opened.")

    browser = None
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.connect_over_cdp(
                f"wss://connect.browserbase.com?apiKey={api_key}"
            )
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=60_000)

            cards = page.locator(
                '[data-testid="property-card"], '
                '[role="listitem"][aria-label$=", Property"], '
                '[data-testid="hotel-card"], [data-testid="result-card"], '
                '.S0Ps, .GcAs'
            )
            try:
                cards.first.wait_for(state="visible", timeout=45_000)
            except PlaywrightTimeoutError:
                # Preserve an explicit empty result if a CAPTCHA, consent wall, or
                # site redesign prevents the normal result cards from appearing.
                pass

            offers = _get_cards(page)
            if not offers:
                # Some providers hydrate the result list after the first page paint.
                # Scroll the results region once and allow a short second render.
                try:
                    page.locator("main").last.evaluate(
                        "element => element.scrollTo(0, element.scrollHeight)"
                    )
                    page.wait_for_timeout(5_000)
                except Exception:
                    pass
                offers = _get_cards(page)
            main = page.locator("main")
            body_text = ""
            if main.count():
                try:
                    body_text = main.first.inner_text(timeout=5_000)
                except PlaywrightTimeoutError:
                    pass
            if not body_text:
                body_text = page.locator("body").inner_text(timeout=5_000)

            page_title = page.title()
            if expected_location and not _page_matches_destination(
                expected_location, page_title, body_text
            ):
                requested_city = expected_location.split(",", maxsplit=1)[0].strip()
                raise RuntimeError(
                    f"The provider returned a page that does not match "
                    f"{requested_city!r} (page title: {page_title!r}). "
                    "Results were discarded to avoid showing hotels for the wrong city."
                )

            message = ""
            diagnostics = {
                "matching_card_count": cards.count(),
                "kayak_detail_link_count": page.locator('a[href*="-details/"]').count(),
                "booking_title_link_count": page.locator('a[data-testid="title-link"]').count(),
                "body_excerpt": " ".join(body_text.split())[:600],
            }
            if not offers:
                lowered = body_text.casefold()
                if "captcha" in lowered or "verify you are human" in lowered:
                    message = (
                        "The provider presented a verification page; no listings were "
                        "read. Open the search link directly or try again later."
                    )
                elif "no properties" in lowered or "no results" in lowered:
                    message = "The provider reports no properties for these dates."
                else:
                    card_count = cards.count()
                    message = (
                        "The provider page loaded, but no supported hotel cards were "
                        f"extractable (matching card containers: {card_count}). "
                        "Open the result link to view the provider's listings."
                    )

            return {
                "title": page_title,
                "final_url": page.url,
                "provider": parsed_url.hostname,
                "offers": offers,
                "message": message,
                "diagnostics": diagnostics,
            }
        finally:
            if browser is not None:
                browser.close()