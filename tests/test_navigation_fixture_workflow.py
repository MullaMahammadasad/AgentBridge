import functools
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import local_orchestrator as orchestrator
from json_browser import JSONBrowser


FIXTURE_DIR = Path(__file__).parent / "fixtures"


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


class NavigationFixtureWorkflow(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        handler = functools.partial(QuietHandler, directory=str(FIXTURE_DIR))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.fixture_url = f"{cls.base_url}/navigation_fixture.html"
        cls.target_url = f"{cls.base_url}/target.html"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    async def asyncSetUp(self):
        self.browser = JSONBrowser(headless=True, rate_limit=False)
        await self.browser.initialize()
        orchestrator.browser = self.browser

    async def asyncTearDown(self):
        orchestrator.browser = None
        await self.browser.shutdown()

    async def test_navigation_and_extraction_workflow(self):
        navigate = await self.browser.navigate(self.fixture_url)
        self.assertTrue(navigate["success"])
        self.assertEqual(navigate["browser_state"]["url"], self.fixture_url)
        self.assertEqual(navigate["browser_state"]["title"], "Controlled Fixture")

        extracted = await self.browser.extract({
            "ids": {"css": ".record", "attr": "data-id", "all": True},
            "titles": {"css": ".record .title", "all": True},
            "statuses": {"css": ".record .status", "all": True},
        })
        self.assertTrue(extracted["success"])
        self.assertEqual(extracted["action_result"]["extracted"], {
            "ids": ["record-1", "record-2"],
            "titles": ["Alpha", "Beta"],
            "statuses": ["ready", "pending"],
        })

    async def test_independent_plan_outcome(self):
        plan = {
            "steps": [
                {"action": "navigate", "params": {"url": self.fixture_url}},
                {
                    "action": "extract",
                    "params": {
                        "patterns": {
                            "titles": {"css": ".record .title", "all": True}
                        }
                    },
                },
            ]
        }
        with patch.object(orchestrator, "plan_with_ollama", return_value=plan), patch.object(
            orchestrator,
            "pagination_fallback_plan",
            return_value={"enabled": False},
        ):
            result = await orchestrator._run_internal(
                orchestrator.RunRequest(goal="fixture workflow", require_confirmation=False)
            )

        self.assertEqual(result["status"], "done")
        self.assertEqual(result["plan"]["steps"], plan["steps"])
        self.assertEqual(result["results"][0]["result"]["browser_state"]["url"], self.fixture_url)
        self.assertEqual(
            result["results"][1]["result"]["action_result"]["extracted"]["titles"],
            ["Alpha", "Beta"],
        )
        self.assertFalse(any(item.get("fallback") for item in result["results"]))

    async def test_prerequisite_failure_stops_plan(self):
        plan = {
            "steps": [
                {"action": "navigate", "params": {"url": "invalid://fixture"}},
                {
                    "action": "extract",
                    "params": {"patterns": {"titles": ".record .title"}},
                },
            ]
        }
        with patch.object(orchestrator, "plan_with_ollama", return_value=plan), patch.object(
            orchestrator,
            "pagination_fallback_plan",
            return_value={"enabled": False},
        ):
            result = await orchestrator._run_internal(
                orchestrator.RunRequest(goal="fixture workflow", require_confirmation=False)
            )

        self.assertEqual(result["status"], "failed")
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["step"]["action"], "navigate")
        self.assertIn("error", result["results"][0])

    async def test_malformed_patterns_are_rejected(self):
        result = await self.browser.extract({
            "titles": {"all": True},
        })
        self.assertFalse(result["success"])
        self.assertIn("Malformed extraction pattern", result["error"])

    async def test_active_tab_id_matches_stable_id_after_closing_first_tab(self):
        first = await self.browser.create_tab()
        second = await self.browser.create_tab()
        third = await self.browser.create_tab()
        first_id = first["action_result"]["id"]
        third_id = third["action_result"]["id"]

        await self.browser.switch_tab(third_id)
        await self.browser.close_tab(first_id)
        state = await self.browser.get_state()

        self.assertEqual(state["browser_state"]["active_tab_id"], third_id)
        self.assertEqual(
            state["browser_state"]["tabs"],
            [
                {"id": "page_0", "url": "about:blank"},
                {"id": second["action_result"]["id"], "url": "about:blank"},
                {"id": third_id, "url": "about:blank"},
            ],
        )

    async def test_target_tab_is_invalidated_after_close(self):
        created = await self.browser.create_tab()
        page_id = created["action_result"]["id"]
        await self.browser.switch_tab(page_id)
        await self.browser.navigate(self.target_url)

        closed = await self.browser.close_tab(page_id)
        self.assertTrue(closed["success"])
        tabs = await self.browser.list_tabs()
        self.assertFalse(any(tab["id"] == page_id for tab in tabs["action_result"]["tabs"]))

        switched = await self.browser.switch_tab(page_id)
        self.assertFalse(switched["success"])
        self.assertIn("Unknown tab", switched["error"])

        created_again = await self.browser.create_tab()
        self.assertNotEqual(created_again["action_result"]["id"], page_id)

    async def test_confirm_stops_after_failed_prerequisite(self):
        run_id = "confirm-prerequisite"
        orchestrator.pending_confirmations[run_id] = {
            "request": {
                "goal": "confirm prerequisite",
                "require_confirmation": True,
            },
            "plan": {
                "steps": [
                    {"action": "navigate", "params": {"url": "invalid://fixture"}},
                    {
                        "action": "extract",
                        "params": {"patterns": {"titles": ".record .title"}},
                    },
                ]
            },
        }
        with patch.object(orchestrator, "get_browser", return_value=self.browser):
            result = await orchestrator.confirm_run(
                orchestrator.ConfirmRequest(run_id=run_id, approve=True)
            )

        self.assertEqual(result["status"], "failed")
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["step"]["action"], "navigate")

    async def test_fallback_provenance_is_visible(self):
        plan = {
            "steps": [
                {"action": "navigate", "params": {"url": self.fixture_url}},
            ]
        }
        fallback = {
            "enabled": True,
            "item_selector": ".record",
            "fields": {"titles": ".title"},
            "next_selector": "#missing-next",
            "max_pages": 5,
        }
        with patch.object(orchestrator, "plan_with_ollama", return_value=plan), patch.object(
            orchestrator,
            "pagination_fallback_plan",
            return_value=fallback,
        ):
            result = await orchestrator._run_internal(
                orchestrator.RunRequest(goal="fixture workflow", require_confirmation=False)
            )

        fallback_result = next(item for item in result["results"] if item.get("fallback"))
        self.assertTrue(fallback_result["fallback"])
        self.assertIn("Could not confirm", fallback_result.get("error", ""))


if __name__ == "__main__":
    unittest.main()
