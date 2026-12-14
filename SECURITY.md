# Security Policy

## Supported versions

AgentBridge is currently a prototype. There is no supported or production release line, and no fixed security support window.

The `main` branch and files in this repository are the only sources considered for security reports. Security fixes will be applied to `main` when resources permit.

## Reporting a vulnerability

Use GitHub's **private vulnerability reporting** feature for this repository:

1. Open the repository on GitHub.
2. Select **Security**.
3. Select **Report a vulnerability**.
4. Provide the affected file or endpoint, a minimal reproduction, expected behavior, and actual behavior.

Do not publicly disclose a vulnerability before the maintainers have had a chance to investigate and publish a fix.

If private vulnerability reporting is unavailable, open an issue requesting a private contact channel. Do not include credentials, secrets, authentication data, or sensitive captured browser data in the issue.

## Security boundaries

The browser, orchestrator, and REST service can interact with external networks and can read or modify website state. Deploy only to an environment you control and authorize.

The current implementation does **not** provide a complete security boundary:

- The REST service does not implement API-key or user authentication.
- CORS currently allows every origin.
- The WebSocket endpoint does not implement authentication or authorization.
- The orchestrator stores pending confirmation records in process memory.
- Browser profiles and storage state may contain cookies or session credentials.
- The download and upload features operate on local filesystem paths.
- Domain controls are optional and disabled when `ALLOW_DOMAINS` is empty.
- Confirmation is based on configurable keywords and is not an identity or transaction approval system.
- The prototype can execute generated CSS selectors and page operations; it does not fully sandbox content or model-generated plans.
- The service is intended for local development unless additional network isolation and access controls are added.

## Deploying safely

Until authentication and isolation are implemented, run the services only on loopback or in a private network, and bind the browser service to `127.0.0.1` rather than `0.0.0.0`.

Before deployment:

- Put the services behind an authenticated reverse proxy.
- Restrict CORS to known origins.
- Set `ALLOW_DOMAINS` to an explicit allowlist.
- Keep `AUTONOMOUS_MODE=false`.
- Set confirmation keywords appropriate to the deployment.
- Disable or restrict the WebSocket endpoint if it is not required.
- Run Chromium in a dedicated OS user, container, or virtual machine.
- Do not expose uploaded, downloaded, artifact, profile, or log directories publicly.
- Mount browser profiles and persistent storage as read/write volumes only when persistence is required.
- Add rate limits, timeouts, and request-size limits at the proxy or application layer.
- Ensure TLS terminates before traffic reaches a public deployment.

Example development-only domain allowlist:

```bash
ALLOW_DOMAINS=example.com,quotes.toscrape.com
```

## Secrets and browser state

Do not commit:

- API keys or passwords
- Ollama credentials
- Browser cookies or storage state
- Authentication-session dumps
- Private keys or payment credentials
- Captured personal or confidential page data
- Downloaded files that contain sensitive information

Keep persistent profiles under a private directory and use least-privilege access. The repository currently contains examples that use demonstration credentials; these must not be reused as production credentials.

## Payments and user approval

AgentBridge must not be treated as a transaction authorization system. A confirmation prompt or keyword match does not authenticate the user and does not prove approval.

Before allowing account changes, purchases, money transfers, or irreversible actions:

- Require verified human identity and an explicit signed approval.
- Bind approval to the exact action and target.
- Re-validate server-side domain and amount constraints.
- Keep an append-only audit record.
- Provide a cancel mechanism and failure-safe timeout.
- Require step-up authentication for sensitive actions.

## Destructive automation

Browser automation may submit forms, delete records, upload files, or modify third-party accounts. Test plans only against controlled accounts and fixtures until the action is reviewed.

Recommended safeguards:

- Separate test and production browser profiles.
- Deny navigation outside an explicit domain allowlist.
- Reject unknown plan actions.
- Stop execution after a failed prerequisite.
- Remove closed or failed tab handles instead of continuing from stale state.
- Record model-generated plans and fallback provenance in artifacts.
- Do not pass local credential files or sensitive environment variables into browser actions.

## Dependency and browser safety

- Pin dependencies for reproducible builds.
- Reconcile `requirements.txt` with `setup.py` before release.
- Convert `requirements.txt` from UTF-16 to UTF-8 for standard tooling compatibility.
- Update Playwright and Chromium regularly and run known-bad page fixtures.
- Scan Python dependencies for known vulnerabilities.
- Restrict Chromium launch flags and disable unnecessary features.
- Avoid running browsers as root.

## Known prototype gaps

The following security and reliability gaps are known and should block public or production use:

- Missing authentication and authorization
- No API key or HMAC verification despite payment/authentication concepts mentioned by the project
- Wildcard CORS
- Unauthenticated WebSocket control
- Missing mature tab/closed-target invalidation
- Incomplete routes that reference unimplemented library methods
- Non-deterministic Ollama-generated plans
- Stale browser state may be treated as successful
- Insufficient extraction validation
- No formal test suite or security scan configuration

## Security verification

Before a release, at minimum verify:

- Authentication and authorization on every state-changing route
- Origin and WebSocket access controls
- Domain allowlisting and SSRF/navigation boundaries
- Profile, cookie, download, upload, log, and artifact permissions
- Container/root-process isolation
- Dependency and secret scanning
- Confirmation and cancellation behavior
- Closed-tab and stale-target behavior
- Step failure propagation without false success





