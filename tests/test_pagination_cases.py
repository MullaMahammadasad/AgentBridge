import asyncio
import unittest
from unittest.mock import patch

import local_orchestrator as orchestrator
from json_browser.chromium_bridge import ChromiumBridge


class FakeLocator:
    def __init__(self, counts):
        self.counts = counts

    async def count(self):
        if isinstance(self.counts, list):
            return self.counts.pop(0)
        return self.counts

    async def is_disabled(self):
        return False


class FakePage:
    def __init__(self, counts):
        self.counts = counts

    def locator(self, selector):
        return FakeLocator(self.counts.get(selector, 0))


class FakeBridge:
    def __init__(self, counts):
        self.page = FakePage(counts)

    def _page(self):
        return self.page


class FakeBrowser:
    def __init__(self, counts=None, recovered=False, click_success=False):
        self.bridge = FakeBridge(counts or {})
        self.recovered = recovered
        self.click_success = click_success

    async def get_state(self):
        return {"url": "https://example.com"}

    async def extract(self, patterns):
        return {
            "success": True,
            "action_result": {"extracted": {"title": ["A"]}},
        }

    async def click(self, selector, timeout=5000):
        if self.recovered:
            return {"success": True, "recovered": True}
        if self.click_success:
            return {"success": True}
        raise AssertionError("click should not run")

    async def wait_for(self, selector, timeout=5000, state="visible"):
        if self.click_success:
            return {"success": True}
        raise AssertionError("wait_for should not run")


class DisconnectBrowser:
    def __init__(self):
        self.bridge = ChromiumBridge(headless=True)

    async def initialize(self):
        await self.bridge.launch()
        await self.bridge.new_page()
        await self.bridge.navigate(
            "data:text/html,%3Ca%20class=%27next%27%20href=%27%23%27%3Enext%3C/a%3E"
        )

    async def get_state(self):
        return {"url": self.bridge._page().url}

    async def extract(self, patterns):
        return {
            "success": True,
            "action_result": {"extracted": {"title": ["A"]}},
        }

    async def click(self, selector, timeout=5000):
        await self.bridge._browser.close()
        recovered = await self.bridge.ensure_page()
        return {"success": True, "recovered": recovered}

    async def wait_for(self, selector, timeout=5000, state="visible"):
        raise AssertionError("wait_for should not run after recovery")

    async def close(self):
        await self.bridge.close()


class PaginationCases(unittest.IsolatedAsyncioTestCase):
    async def run_pagination(self, browser):
        orchestrator.browser = browser
        fallback = {
            "enabled": True,
            "item_selector": ".item",
            "fields": {"title": ".title"},
            "next_selector": ".next",
            "max_pages": 5,
        }
        with patch.object(orchestrator, "plan_with_ollama", return_value={"steps": []}), patch.object(
            orchestrator, "pagination_fallback_plan", return_value=fallback
        ):
            return await orchestrator._run_internal(
                orchestrator.RunRequest(goal="pagination", require_confirmation=False)
            )

    async def test_normal_last_page_is_done(self):
        result = await self.run_pagination(FakeBrowser(
            counts={".next": [1, 0]}, click_success=True
        ))
        self.assertEqual(result["status"], "done")
        self.assertFalse(any("error" in item for item in result["results"]))

    async def test_wrong_next_selector_is_partial(self):
        counts = {
            ".next": 0,
            orchestrator.COMMON_NEXT_SELECTORS: 1,
        }
        result = await self.run_pagination(FakeBrowser(counts=counts))
        self.assertEqual(result["status"], "partial")
        self.assertTrue(any("error" in item for item in result["results"]))

    async def test_unusual_missing_next_selector_is_partial(self):
        result = await self.run_pagination(FakeBrowser(counts={}))
        self.assertEqual(result["status"], "partial")
        self.assertTrue(any(
            "Could not confirm there is only one page" in item.get("error", "")
            for item in result["results"]
        ))

    async def test_browser_disconnect_during_pagination_is_partial(self):
        browser = DisconnectBrowser()
        await browser.initialize()
        try:
            result = await self.run_pagination(browser)
            self.assertEqual(result["status"], "partial")
            self.assertTrue(any(item.get("recovered") for item in result["results"]))
        finally:
            await browser.close()

    async def test_confirm_returns_partial_on_recovery(self):
        run_id = "test-confirm"
        orchestrator.pending_confirmations[run_id] = {
            "request": {"goal": "test", "require_confirmation": True},
            "plan": {
                "steps": [{"action": "navigate", "params": {"url": "https://example.com"}}]
            },
        }
        recovered_result = {"success": True, "recovered": True}
        with patch.object(orchestrator, "get_browser", return_value=FakeBrowser()), patch.object(
            orchestrator, "execute_step_with_retry", return_value=recovered_result
        ):
            result = await orchestrator.confirm_run(
                orchestrator.ConfirmRequest(run_id=run_id, approve=True)
            )
        self.assertEqual(result["status"], "partial")
        self.assertTrue(result["results"][0]["result"]["recovered"])


if __name__ == "__main__":
    unittest.main()
