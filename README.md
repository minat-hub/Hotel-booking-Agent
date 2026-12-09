# StayScout - Multi-Agent Hotel Research

StayScout is an agentic-AI proof of concept for researching live hotel listings. A local Ollama language model observes the workflow state and chooses the next action from a constrained list of specialist tools. It has a bounded action loop, can retry an empty provider fetch once, and records its decisions. Hotel data extraction and price/rating ordering remain deterministic so the system never asks the model to invent listing facts. No OpenAI API key is used. Because inference is local, Ollama must be installed and running on the same machine; this avoids hosted-model quotas, but local inference can still be slow on modest hardware.

## Agents

1. **Research coordinator** uses a local Ollama model to choose the next allowed action from the current observation and the user's goal.
2. **Destination specialist** uses Kayak's destination autocomplete, requires an exact city match, submits Kayak's own search form to obtain its provider destination ID, then applies the requested dates and guest count.
3. **Availability researcher** opens the search through Browserbase and extracts visible hotel cards; the coordinator may retry once if none are found.
4. **Offer analyst** normalizes displayed prices and ratings and removes duplicate listings.
5. **Recommendation specialist** orders results according to the coordinator's selected priority.
6. **Digest writer** produces a factual summary from the extracted offer data.

The observe → decide → act loop and allowlisted actions are in `hotel_agents.py`; individual agents are separate components and every coordinator decision is visible in the dashboard's decision log.

## Requirements

- macOS, Windows, or Linux
- Python 3.12 or 3.13
- [`uv`](https://docs.astral.sh/uv/)
- [Ollama](https://ollama.com/) for local model inference
- Browserbase account and API key

## Setup

### Install Ollama on Windows

1. Download and install Ollama for Windows from [ollama.com/download](https://ollama.com/download).
2. Open **PowerShell** or the VS Code terminal. Download StayScout's default model:

	```powershell
	ollama pull qwen2.5:3b
	```

3. Confirm the model is installed:

	```powershell
	ollama list
	```

The Ollama app normally starts its local service. If StayScout says Ollama is not responding, open another terminal and run `ollama serve`, leaving that terminal open. If PowerShell says `ollama` is not recognized, close and reopen VS Code/PowerShell after installation so PATH is refreshed.

### Install Ollama on macOS

1. Download Ollama from [ollama.com/download](https://ollama.com/download) and install the app. Choose the build that matches your computer.
2. Open Ollama once and allow it to run.
3. In a VS Code terminal, download StayScout's default model:

	```sh
	ollama pull qwen2.5:3b
	```

4. Confirm the model is installed:

	```sh
	ollama list
	```

Ollama usually starts its local service when you open the app. If StayScout says Ollama is not responding, start the service with `ollama serve` in a terminal and leave it running. If the `ollama` command is not found after installing, close and reopen VS Code so its terminal refreshes the PATH.

### Install project dependencies and start StayScout

From the project directory, on Windows use PowerShell and on macOS/Linux use a terminal:

```sh
uv sync
uv run streamlit run app.py
```

Enter your Browserbase API key in the app's sidebar, then search a destination with dates, number of adults, and a natural-language priority. The coordinator defaults to `qwen2.5:3b`; override it with `OLLAMA_MODEL` and the local Ollama address with `OLLAMA_BASE_URL` if needed. 

The Python environment is project-local (`.venv`) and managed by uv. The repository's `.python-version` file selects its supported Python runtime.

## Automatic daily collection and email

The daily scheduler is built into the StayScout app. Once the app is running and its settings are valid, it starts the daily monitor automatically. Set the time in the sidebar's **Run every day at** picker and select **Save schedule time**; if monitoring is already on, it is rescheduled immediately. Use **Pause daily monitor** or **Start daily monitor** in the sidebar to control it. The initial schedule is **09:00 in the computer's local timezone** (or `SCHEDULE_TIMEZONE` if configured). BROWSERBASE_API_KEY can be gotten from here - https://docs.browserbase.com/welcome/getting-started

1. Copy `.env.example` to `.env` and set `BROWSERBASE_API_KEY` and `WATCH_LOCATION`.
2. Fill in the SMTP host, port, username, password, and sender in `.env`. Use an app-specific SMTP password when supported; never commit `.env`. Set the recipient in the dashboard's **Daily email report** panel (or optionally use `REPORT_TO_EMAIL` as a fallback).
3. Install dependencies with `uv sync`.
4. Start StayScout normally with `uv run streamlit run app.py`; the sidebar reports whether the daily monitor is running and its next run time.
5. To test delivery and collection immediately, run `uv run python automation.py --run-now` in a terminal.

Each scheduled run defaults to checking in tomorrow and checking out three days from that run date (a two-night stay), so dates roll forward automatically even if old `WATCH_CHECK_IN`/`WATCH_CHECK_OUT` values remain in `.env`. To use fixed dates, set both values and explicitly set `WATCH_USE_FIXED_DATES=true`. `DAILY_RUN_TIME` provides the initial 24-hour `HH:MM` schedule, which can later be changed in the app. Optionally set `SCHEDULE_TIMEZONE` to an IANA zone such as `America/Toronto`. Keep the StayScout process running, the computer awake, and Ollama available: the embedded scheduler stops when the app process exits or the computer sleeps. The dashboard validates and normalizes the recipient's email syntax, then saves it for the scheduler. This verifies formatting only not that the mailbox exists or can receive mail. Reports are stored in `data/stayscout.sqlite3` and shown in **Recent automated reports**.

## Notes and limitations

- Search availability and prices come from live third-party pages and can change before checkout.
- Kayak may redirect to a partner such as Booking.com. StayScout verifies that the returned page title matches the requested city and discards results if it detects a mismatch. It reports only fields it can extract from visible result cards and links to the provider page for the full listing.
- Travel sites can change their page markup or show consent/verification pages. When no supported cards are detected, the app reports that instead of fabricating hotel results.
