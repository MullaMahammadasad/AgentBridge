# AgentBridge: project map

Based on the `main` branch at commit `328490f`.

## 1. System map

There are two separate ways in. The orchestrator does **not** go through the REST service.

```mermaid
flowchart TB
    U(["User / AI agent"])

    subgraph P1["Path A: direct control"]
        LTE["llama_task_executor.py<br/>CLI: task to action list"]
        SVC["json_browser_service.py<br/>FastAPI REST + WebSocket :8000"]
    end

    subgraph P2["Path B: planned runs"]
        ORC["local_orchestrator.py<br/>plan, execute, retry, paginate"]
        ART[("artifacts/<br/>JSON + CSV")]
    end

    subgraph LIB["json_browser library"]
        CORE["core.py<br/>JSONBrowser"]
        RL["rate_limiter.py<br/>10 req/s"]
        SM["state_manager.py<br/>state + extraction"]
        TM["tab_manager.py"]
        CB["chromium_bridge.py<br/>Playwright wrapper"]
    end

    OLL[["Ollama<br/>qwen2.5:1.5b"]]
    WEB(("Chromium to websites"))

    U --> LTE
    U -->|HTTP / WS| SVC
    U -->|POST /run| ORC
    LTE -->|prompt| OLL
    LTE -->|HTTP| SVC
    ORC -->|prompt| OLL
    ORC -->|import| CORE
    ORC --> ART
    SVC -->|import| CORE
    CORE --> RL
    CORE --> SM
    CORE --> TM
    CORE --> CB
    SM --> CB
    TM --> CB
    CB --> WEB
```

## 2. What happens on `POST /run`

```mermaid
flowchart TD
    A["goal + start_url"] --> B["Get or create browser"]
    B --> C["Ollama writes a JSON plan"]
    C --> D["Clean the plan<br/>drop type/select unless goal needs forms<br/>force start_url as step 1"]
    D --> E{"Confirmation keyword<br/>matched?"}
    E -->|yes| F["Return run_id, wait for /confirm"]
    E -->|no| G["Execute steps with retry"]
    G --> H["Second Ollama call:<br/>pagination fallback"]
    H --> I["Extract, click next, repeat<br/>stop at last page, error or recovery"]
    I --> J["status: done, partial or failed"]
    F --> K["/confirm executes steps only<br/>no pagination"]
```

## 3. File map

| Path | Role |
|---|---|
| `json_browser/core.py` | Public actions; wraps each result as `{success, browser_state, action_result, error}` |
| `json_browser/chromium_bridge.py` | Launch, navigate, click, type, upload, download |
| `json_browser/state_manager.py` | URL, title, tabs; extraction by CSS selector |
| `json_browser/tab_manager.py` | Create, list, switch tabs |
| `json_browser/validators.py` | REST request models |
| `json_browser/errors.py`, `logger.py`, `rate_limiter.py` | Support |
| `json_browser_service.py` | REST and WebSocket server |
| `local_orchestrator.py` | Planner and executor (largest file, 774 lines) |
| `llama_task_executor.py` | Command-line client for the service |
| `tests/test_pagination_cases.py` | Pagination status and recovery tests |
| `examples/` | Library, service, login, upload, download, pagination demos |
| `sandbox/` | Local HTML test pages |
| `artifacts/`, `logs/`, `state/`, `downloads/` | Run output tracked in git |

## 4. Open problems

| Problem | Where |
|---|---|
| No authentication, CORS `*`, binds to `0.0.0.0` | service |
| Confirmation never triggers unless `REQUIRE_CONFIRM_KEYWORDS` is set | `needs_confirmation` |
| `ALLOW_DOMAINS` checks `navigate` and `start_url`, not where a click leads | orchestrator |
| `/confirm` skips pagination | orchestrator |
| "Persistent" mode gets no `user_data_dir`, so nothing persists | service `lifespan` |
| Calls to missing things: `execute_script`, `close_tab`, and a `/wait_for` route | service, task executor |
| Recovery restores the URL, not other page state | `chromium_bridge.ensure_page` |
| Old run output, including a public demo site's session cookie, is still tracked | `state/`, `logs/` |

**Fixed since the first map:** pagination dedupes on the whole item, failed actions raise so retries run, pagination reports incomplete runs as `partial`, and a closed browser is relaunched.
