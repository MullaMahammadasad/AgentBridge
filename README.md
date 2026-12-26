# AgentBridge

AgentBridge is an experimental, AI-oriented web automation platform. It combines a Playwright/Chromium execution layer with a JSON action model and optional local planning through Ollama. The project is intended to turn human-facing web pages into structured results that autonomous agents can inspect and act on.

> **Project status:** prototype. Browser navigation and isolated extraction/pagination demonstrations exist, but reliable end-to-end execution and production integration are not established.

## What is implemented

The repository contains:

- `json_browser/` - a Python library for launching Chromium and executing browser actions.
- `json_browser_service.py` - a FastAPI REST and WebSocket service for direct browser control.
- `local_orchestrator.py` - an Ollama-powered orchestration API that creates plans, executes them, retries actions, and optionally saves JSON/CSV artifacts.
- `llama_task_executor.py` - an HTTP client that asks an Ollama model to generate browser actions and sends them to the REST service.
- `examples/` - library, REST client, persistent-profile, pagination, login, upload, and sandbox demonstrations.
- `artifacts/` - 11 recorded JSON/CSV runs from April 27-28, 2026.
- `sandbox/` - a local HTML fixture for basic action testing.

The implemented browser actions include navigate, screenshot, extract, click, type, select, wait, tab creation/listing/switching, dialog handling, file upload, storage-state saving, and download handling.

## Current reliability

All 11 supplied run artifacts are marked `status: "done"`, but none should be interpreted as a clean end-to-end pass. They were recorded before the current status, recovery and pagination fixes:

- Navigation worked in an April 27 run.
- Text extraction worked in isolation, including homepage title and quote/author extraction.
- Pagination reached `/page/2/` in run `055949`, but extraction after the click returned null values.
- Closed-browser or closed-target failures occurred without reliable invalidation of stale tab handles.
- Some runs ended with a successful final state read even when a planned step had failed.

The orchestrator now returns `partial` when results contain an error or a browser recovery. Focused tests are in `tests/test_pagination_cases.py`:

```bash
python -m unittest tests.test_pagination_cases -v
```

See `artifacts/` and `Project Progress and Milestones.docx` for the recorded evidence.

## Architecture

```text
Natural-language goal
        |
        v
Ollama planning / local orchestrator
        |
        v
JSON plan: { action, params }
        |
        v
JSONBrowser -> ChromiumBridge -> Playwright -> Chromium
        |
        v
Step results + browser state + optional JSON/CSV artifacts
```

### Core modules

| Module | Responsibility |
| --- | --- |
| `chromium_bridge.py` | Low-level Playwright/Chromium launch and page operations |
| `core.py` | Library-facing `JSONBrowser` action methods and per-action response wrapping |
| `tab_manager.py` | Tab creation and tab selection |
| `state_manager.py` | Browser-state snapshots and CSS/attribute extraction |
| `validators.py` | Pydantic request models for the REST service |
| `rate_limiter.py` | Per-client request throttling |
| `errors.py` / `logger.py` | Launch errors and logging |

## Installation

The metadata in `setup.py` requires Python packages such as Playwright, FastAPI, Uvicorn, Pydantic, WebSockets, and Beautiful Soup. The repository has a pinned `requirements.txt`, but it is UTF-16 encoded. Convert it to UTF-8 before using some standard pip/build tooling.

```bash
git clone https://github.com/MullaMahammadasad/AgentBridge.git
cd AgentBridge

python -m venv .venv
source .venv/bin/activate

iconv -f UTF-16 -t UTF-8 requirements.txt > requirements-utf8.txt
python -m pip install -r requirements-utf8.txt
python -m pip install -e .
python -m playwright install chromium
```

Pinned requirements are:

- Playwright 1.40.0
- FastAPI 0.104.1
- Uvicorn 0.24.0
- Pydantic 2.5.0
- WebSockets 12.0
- Beautiful Soup 4.12.2

`setup.py` declares minimum versions instead of these pins, so installs from the two dependency declarations can resolve differently.

## Library usage

```python
import asyncio
from json_browser import JSONBrowser


async def main():
    browser = JSONBrowser(mode="fresh", headless=False)
    await browser.initialize()

    try:
        await browser.navigate("https://quotes.toscrape.com/")
        result = await browser.extract({
            "title": "h1",
            "quotes": {"css": ".quote .text", "all": True},
            "authors": {"css": ".quote .author", "all": True},
        })
        print(result)
    finally:
        await browser.shutdown()


asyncio.run(main())
```

Extraction accepts:

- A CSS string: `{"title": "h1"}`
- A dictionary with `css`, optional `attr`, and optional `all`: `{"links": {"css": "a", "attr": "href", "all": true}}`

Malformed or unsupported extraction specifications are not a consistent validated API contract; missing selectors return null/empty values in `StateManager`, while list values passed as patterns may raise before dispatch.

## REST service

Start the browser service:

```bash
python json_browser_service.py
```

The default port is `8000`. A port can be supplied as the first argument:

```bash
python json_browser_service.py 5001
```

Key endpoints:

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Active mode and browser/client status |
| `GET` | `/state` | Best-effort URL, title, tabs, and active tab |
| `POST` | `/navigate` | Navigate to a URL |
| `POST` | `/click` | Click a CSS selector |
| `POST` | `/type` | Fill/type text into an element |
| `POST` | `/key` | Press a keyboard key |
| `POST` | `/select` | Select a dropdown value |
| `POST` | `/extract` | Extract by named CSS patterns |
| `POST` | `/screenshot` | Capture a full or viewport screenshot |
| `POST` | `/tabs/create` | Create a tab |
| `POST` | `/tabs/switch` | Switch to a tab |
| `GET` | `/tabs/list` | List tabs |
| `POST` | `/tabs/close` | Request tab closure |
| `POST` | `/chromium/mode/switch` | Select fresh or persistent mode |
| `WebSocket` | `/ws/sync` | Send `ping` or `screenshot` messages and receive JSON |

`POST /execute-script` and `POST /tabs/close` are declared by the service, but the corresponding `JSONBrowser.execute_script` and `JSONBrowser.close_tab` methods are not present in the reviewed implementation. Treat those routes as incomplete until implemented and tested.

Example:

```bash
curl http://127.0.0.1:8000/health
curl -X POST http://127.0.0.1:8000/navigate \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://example.com"}'
```

## Ollama orchestrator

The local orchestrator turns a natural-language goal into a plan using Ollama, executes the allowed actions, then attempts a fallback pagination/extraction pass.

Install and run Ollama with an available model, for example:

```bash
ollama pull qwen2.5:1.5b-instruct
```

Start the app with Uvicorn:

```bash
OLLAMA_MODEL=qwen2.5:1.5b-instruct \
uvicorn local_orchestrator:app --host 0.0.0.0 --port 8001
```

The available environment variables include:

| Variable | Default | Purpose |
| --- | --- | --- |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama API base URL |
| `OLLAMA_MODEL` | `qwen2.5:1.5b-instruct` | Planning model |
| `ALLOW_DOMAINS` | empty | Comma-separated navigation allowlist |
| `MAX_STEPS` | `20` | Maximum planned steps |
| `ACTION_RETRY_COUNT` | `1` | Retries per action |
| `ARTIFACTS_DIR` | `artifacts` | JSON/CSV output directory |
| `PAGINATION_MAX_PAGES` | `50` | Maximum fallback pages |
| `AUTONOMOUS_MODE` | `false` | Skip confirmation and require a start URL or URL in the goal |
| `AUTONOMOUS_HEADLESS` | `true` | Use headless mode in autonomous mode |

Orchestrator endpoints:

```text
POST /run
POST /run_and_save
POST /confirm
POST /shutdown
```

`/run` requires a JSON body with `goal`; `start_url`, `profile_name`, `headless`, and `require_confirmation` are optional.

```bash
curl -X POST http://127.0.0.1:8001/run \
  -H 'Content-Type: application/json' \
  -d '{
    "goal":"Navigate to https://quotes.toscrape.com/ and extract quote and author",
    "start_url":"https://quotes.toscrape.com/",
    "headless":true
  }'
```

Use `run_and_save` for JSON and CSV artifacts. `status` is `done` when no error or browser recovery was recorded, `partial` when one was, and `failed` if the browser is unavailable before pagination. `done` does not prove the extracted data is complete or correct.

## Recorded artifact format

Each run artifact contains:

- `plan.steps` - the planned action list.
- `results` - step outcomes, errors, warnings, and pagination fallback items.
- `final_state` - the final browser snapshot.
- `status` - `done`, `partial` or `failed`.

Example plan shape:

```json
{
  "steps": [
    {"action": "navigate", "params": {"url": "https://quotes.toscrape.com/"}},
    {"action": "extract", "params": {"patterns": {
      "title": "h1",
      "quotes": {"css": ".quote .text", "all": true}
    }}}
  ]
}
```

The final state can be stale after target closure or browser failure. Judge the plan from step-level `success`/`error` records and extracted data, not from `final_state` alone.

## Examples

- `python examples/library_usage.py` - direct library usage and tabs
- `python examples/service_client.py` - REST client against port `5001`
- `python examples/sandbox_actions.py` - local fixture covering login, dynamic content, dropdowns, alerts, and screenshots
- `python examples/quotes_check_persist.py` - persistent profile check
- `python llama_task_executor.py` - natural-language task client

The HTTP and WebSocket entry points are implementation prototypes. They have not been proven in a locked, isolated deployment environment.

## Known gaps

- No repeatable, fully passing navigation-extraction acceptance suite.
- Tests cover pagination status and recovery only; there is no end-to-end suite or CI.
- Confirmation never triggers unless `REQUIRE_CONFIRM_KEYWORDS` is set, and `/confirm` skips pagination.
- `ALLOW_DOMAINS` does not check where a click leads.
- The REST service has no authentication and listens on `0.0.0.0`.
- A recovered browser restores the last navigated URL, not typed form text or other page state.
- Extraction input validation is inconsistent.
- Fallback pagination output lacks explicit provenance per source item.
- `/execute-script` and `/tabs/close` reference missing library methods.
- The requirements file encoding and dependency declaration versions should be reconciled.
- MongoDB, Redis, Azure, monitoring, and public deployment features described in the project vision are not established repository functionality.

## Next milestone

Demonstrate a repeatable navigation-to-extraction workflow on a controlled fixture. It should verify the intended URL/page, extracted records, independent plan outcome, prerequisite failure handling, malformed-pattern rejection, tab invalidation after target closure, and fallback provenance.
