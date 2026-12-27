import json
import unittest
from unittest.mock import patch

from llama_task_executor import LlamaTaskExecutor, OLLAMA_NUM_CTX, WEBC_BUDGET


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self):
        self.posts = []
        self.decision_response = {
            "response": '{"action":"final","answer":"done"}',
            "thinking": "",
        }

    def get(self, url, timeout=0):
        return FakeResponse({
            "browser_state": {"url": "https://example.com", "title": "Example"},
            "html": "<html><head><title>Example</title></head><body><a id='go' href='/next'>Next</a></body></html>",
        })

    def post(self, url, json=None, timeout=0):
        self.posts.append({"url": url, "json": json, "timeout": timeout})
        return FakeResponse(self.decision_response)


class IterativeExecutorTests(unittest.TestCase):
    def test_page_context_uses_bounded_webc_json(self):
        executor = LlamaTaskExecutor()
        executor.session = FakeSession()
        context = executor.get_page_context()
        self.assertEqual(context["state"]["url"], "https://example.com")
        self.assertEqual(context["webc_budget"], WEBC_BUDGET)
        self.assertEqual(context["webc"]["title"], "Example")
        self.assertEqual(context["webc"]["actions"][0]["selector"], "#go")

    def test_decision_request_disables_thinking_and_sets_context(self):
        executor = LlamaTaskExecutor()
        executor.session = FakeSession()
        decision = executor.ask_decision(
            "answer task",
            {"state": {"url": "https://example.com"}, "webc": {}},
            [],
            [],
        )
        request = executor.session.posts[-1]["json"]
        self.assertEqual(decision, {"action": "final", "answer": "done"})
        self.assertFalse(request["think"])
        self.assertEqual(request["options"]["num_ctx"], OLLAMA_NUM_CTX)
        self.assertEqual(request["format"], "json")

    def test_iterative_loop_stops_on_final_answer(self):
        executor = LlamaTaskExecutor()
        decisions = iter([
            {"action": "navigate", "params": {"url": "https://example.com"}},
            {"action": "final", "answer": "answer"},
        ])
        with patch.object(executor, "get_page_context", return_value={"webc": {"answer": "answer"}}), patch.object(
            executor, "ask_decision", side_effect=lambda *args: next(decisions)
        ), patch.object(
            executor,
            "execute_action",
            return_value={"success": True, "action_result": {}},
        ):
            result = executor.run_iterative("task")
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["answer"], "answer")
        self.assertEqual(len(result["steps"]), 1)

    def test_iterative_loop_rejects_ungrounded_answer(self):
        executor = LlamaTaskExecutor()
        with patch.object(
            executor,
            "get_page_context",
            return_value={"webc": {"source": "known"}},
        ), patch.object(
            executor,
            "ask_decision",
            return_value={"action": "final", "answer": "invented"},
        ):
            result = executor.run_iterative("task")
        self.assertEqual(result["status"], "failed")
        self.assertIn("not found", result["answer"])

    def test_hacker_news_titles_are_extracted_in_code(self):
        executor = LlamaTaskExecutor()
        calls = []

        def execute(action):
            calls.append(action)
            if action["action"] == "navigate":
                return {"success": True}
            return {
                "success": True,
                "action_result": {
                    "extracted": {
                        "titles": ["Title 1"] if len(calls) == 2 else ["Title 2"]
                    }
                },
            }

        with patch.object(executor, "ask_decision", side_effect=AssertionError("model used")), patch.object(
            executor, "execute_action", side_effect=execute
        ):
            result = executor.run_iterative(
                "Navigate to https://news.ycombinator.com/ and return titles"
            )

        self.assertEqual(result["status"], "done")
        self.assertEqual(result["answer"], ["Title 1", "Title 2"])
        self.assertEqual([call["action"] for call in calls], ["navigate", "extract", "navigate", "extract"])

    def test_quotes_are_extracted_in_code(self):
        executor = LlamaTaskExecutor()
        calls = []

        def execute(action):
            calls.append(action)
            if action["action"] == "navigate":
                return {"success": True}
            return {
                "success": True,
                "action_result": {
                    "extracted": {
                        "texts": ["Quote"],
                        "authors": ["Author"],
                    }
                },
            }

        with patch.object(executor, "ask_decision", side_effect=AssertionError("model used")), patch.object(
            executor, "execute_action", side_effect=execute
        ):
            result = executor.run_iterative(
                "Navigate to https://quotes.toscrape.com/js/ and return all quotes"
            )

        self.assertEqual(result["status"], "done")
        self.assertEqual(result["answer"], [{"text": "Quote", "author": "Author"}] * 3)
        self.assertEqual(
            [call["action"] for call in calls],
            ["navigate", "extract", "navigate", "extract", "navigate", "extract"],
        )

    def test_iterative_loop_enforces_step_limit(self):
        executor = LlamaTaskExecutor()
        with patch.object(executor, "get_page_context", return_value={"webc": {}}), patch.object(
            executor,
            "ask_decision",
            return_value={"action": "click", "params": {"selector": "button"}},
        ), patch.object(
            executor,
            "execute_action",
            return_value={"success": True, "action_result": {}},
        ):
            result = executor.run_iterative("task", max_steps=2)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(len(result["steps"]), 2)


if __name__ == "__main__":
    unittest.main()
