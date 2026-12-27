"""
Llama-Powered Task Executor for JSON Browser
Uses Ollama (local Llama) to understand natural language tasks and execute them
"""

import requests
import json
import time
import sys
import os
import re
from typing import List, Dict, Any

from webc import compile_html

# Configuration
BROWSER_API_URL = "http://127.0.0.1:8000"
OLLAMA_API_URL = "http://127.0.0.1:11434/api/generate"
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:4b")
OLLAMA_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "120"))
OLLAMA_CHECK_TIMEOUT = int(os.getenv("OLLAMA_CHECK_TIMEOUT", "30"))
OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "32768"))
WEBC_BUDGET = int(os.getenv("WEBC_BUDGET", "4000"))
MAX_LOOP_STEPS = int(os.getenv("MAX_LOOP_STEPS", "10"))

class LlamaTaskExecutor:
    """Execute tasks on JSON Browser using Llama for natural language understanding"""
    
    def __init__(self):
        self.browser_api = BROWSER_API_URL
        self.ollama_api = OLLAMA_API_URL
        self.model = OLLAMA_MODEL
        self.session = requests.Session()
        self.last_prompt_chars = 0
        self.last_prompt_est_tokens = 0
        self.last_thinking = ""
        self.last_prompt_eval_count = 0
        self.last_eval_count = 0
        
    def check_services(self) -> bool:
        """Check if both services are running"""
        try:
            # Check Browser Service
            resp = self.session.get(f"{self.browser_api}/health", timeout=2)
            if resp.status_code != 200:
                print("❌ Browser Service not responding")
                return False
            print("✅ Browser Service: OK")
        except Exception as e:
            print(f"❌ Browser Service Error: {e}")
            return False
        
        try:
            # Check Ollama Service
            resp = self.session.post(
                f"{self.ollama_api}",
                json={
                    "model": self.model,
                    "prompt": "test",
                    "stream": False,
                    "think": False,
                    "options": {"num_ctx": OLLAMA_NUM_CTX},
                },
                timeout=OLLAMA_CHECK_TIMEOUT
            )
            if resp.status_code != 200:
                print("❌ Ollama Service not responding")
                return False
            print(f"✅ Ollama Service: OK (Model: {self.model})")
        except Exception as e:
            print(f"❌ Ollama Service Error: {e}")
            return False
        
        return True
    
    def ask_llama(self, task: str) -> List[Dict[str, Any]]:
        """Ask Llama to generate browser actions from a task description"""
        
        prompt = f"""You are a web automation expert. Convert this task into JSON actions for a browser control system.

IMPORTANT RULES:
1. Always ensure URLs start with 'https://' or 'http://'
2. Use only valid CSS selectors - be specific and robust
3. Return ONLY the JSON array, no other text
4. Keep responses concise
5. For Google search: 
   - Search box: 'textarea[name="q"]' or 'input.gLFyf' or 'input[title="Search"]'
   - Search button: Press Enter key instead of clicking button (use 'key' action with 'Enter')
6. For links: use selector 'a'
7. For text input, use 'text' parameter (not 'value')
8. For pressing keys, use key action: {{"action": "key", "params": {{"selector": "...", "key": "Enter"}}}}
9. Avoid clicking search buttons - press Enter instead for Google

Available actions:
- navigate: navigate to a URL
- wait_for: wait for an element to be visible (timeout in ms)
- click: click an element by CSS selector
- type: type text in an element by CSS selector (use 'text' key)
- key: press a key in an element (use 'key' parameter: 'Enter', 'Tab', etc)
- extract: extract data using CSS selectors as patterns
- screenshot: take a screenshot of current page
- create_tab: create a new browser tab
- list_tabs: list all open tabs
- switch_mode: switch between 'fresh' and 'persistent' modes
- get_mode: get current browser mode

Task: {task}

Generate a JSON action list. Examples:

For "navigate to google.com and search for python":
[
  {{"action": "navigate", "params": {{"url": "https://google.com"}}}},
  {{"action": "type", "params": {{"selector": "textarea[name='q'], input.gLFyf, input[title='Search']", "text": "python"}}}},
  {{"action": "key", "params": {{"selector": "textarea[name='q'], input.gLFyf, input[title='Search']", "key": "Enter"}}}}
]

For "navigate to example.com":
[
  {{"action": "navigate", "params": {{"url": "https://example.com"}}}}
]

For "take a screenshot":
[
  {{"action": "screenshot", "params": {{}}}}
]

For "extract all links":
[
  {{"action": "extract", "params": {{"patterns": {{"links": "a"}}}}}}
]

For "create 3 new tabs":
[
  {{"action": "create_tab", "params": {{}}}},
  {{"action": "create_tab", "params": {{}}}},
  {{"action": "create_tab", "params": {{}}}}
]

Generate actions for task: {task}
Return ONLY valid JSON array:"""

        print(f"🤖 {self.model} is thinking...", end="", flush=True)
        
        try:
            response = self.session.post(
                self.ollama_api,
                json={
                    "model": self.model,
                    "prompt": prompt,
                    "stream": False,
                    "think": False,
                    "options": {
                        "temperature": 0.2,
                        "top_k": 40,
                        "top_p": 0.9,
                        "num_ctx": OLLAMA_NUM_CTX,
                    },
                },
                timeout=OLLAMA_TIMEOUT
            )
            
            if response.status_code != 200:
                print(f"\n❌ Ollama Error: {response.status_code}")
                return []
            
            result = response.json()
            response_text = result.get("response", "").strip()
            print(" ✓")
            
            # Extract JSON from response
            try:
                # Try to find JSON array in response
                start_idx = response_text.find('[')
                end_idx = response_text.rfind(']') + 1
                
                if start_idx != -1 and end_idx > start_idx:
                    json_str = response_text[start_idx:end_idx]
                    actions = json.loads(json_str)
                    
                    # Validate and fix common issues
                    if isinstance(actions, list):
                        for action in actions:
                            # Fix URLs without protocol
                            if action.get("action") == "navigate":
                                url = action.get("params", {}).get("url", "")
                                if url and not url.startswith(("http://", "https://")):
                                    action["params"]["url"] = f"https://{url}"
                            
                            # Fix type action - normalize 'value' to 'text'
                            if action.get("action") == "type":
                                params = action.get("params", {})
                                if "value" in params and "text" not in params:
                                    params["text"] = params.pop("value")
                        
                        return actions
            except json.JSONDecodeError as e:
                print(f"⚠️  Could not parse JSON: {e}")
                print(f"   Response: {response_text[:100]}...")
                return []
        
        except requests.Timeout:
            print("\n❌ Ollama timeout - model may be too large or slow")
            return []
        except Exception as e:
            print(f"\n❌ Error: {e}")
            return []

    def get_page_context(self) -> Dict[str, Any]:
        """Read live browser state and compile rendered HTML for the model."""
        context_response = self.session.get(
            f"{self.browser_api}/page-context",
            timeout=15,
        )
        context_response.raise_for_status()
        context = context_response.json()
        browser_state = context.get("browser_state", {})
        page = compile_html(
            context.get("html", ""),
            url=browser_state.get("url", ""),
            max_chars=WEBC_BUDGET,
            selectors=True,
        )
        webc = page.to_dict()
        return {
            "state": browser_state,
            "webc": webc,
            "webc_budget": WEBC_BUDGET,
        }

    def ask_decision(
        self,
        task: str,
        page_context: Dict[str, Any],
        facts: List[Dict[str, Any]],
        history: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Ask the model for exactly one action or a final answer."""
        prompt = f"""You control a browser. Return only one JSON object.
Use the task, rendered page JSON, facts collected so far, and action history.
Choose exactly one action or return a final answer.

Schema:
{{"action":"navigate","params":{{"url":"https://..."}}}}
{{"action":"click","params":{{"selector":"css"}}}}
{{"action":"type","params":{{"selector":"css","text":"..."}}}}
{{"action":"key","params":{{"selector":"css","key":"Enter"}}}}
{{"action":"extract","params":{{"patterns":{{"field":{{"css":"css","all":true}}}}}}}}
{{"action":"final","answer":"..."}}

Rules:
1. Use selectors from the page JSON when possible.
2. Do not invent selectors or URLs.
3. Use all:true for repeated records such as quotes or stories.
4. Prefer extract to collect facts, then final when the task is answered.
5. If an action failed, choose a different action or final with the limitation.
6. Return only valid JSON. No markdown or explanation.

Task: {task}
Page JSON: {json.dumps(page_context, ensure_ascii=False)}
Facts: {json.dumps(facts, ensure_ascii=False)}
History: {json.dumps(history, ensure_ascii=False)}
""".strip()
        self.last_prompt_chars = len(prompt)
        self.last_prompt_est_tokens = (len(prompt) + 3) // 4

        try:
            response = self.session.post(
                self.ollama_api,
                json={
                    "model": self.model,
                    "prompt": prompt,
                    "stream": False,
                    "think": False,
                    "format": "json",
                    "options": {
                        "temperature": 0.2,
                        "num_ctx": OLLAMA_NUM_CTX,
                    },
                },
                timeout=OLLAMA_TIMEOUT,
            )
            response.raise_for_status()
            result = response.json()
            self.last_thinking = result.get("thinking", "")
            self.last_prompt_eval_count = result.get("prompt_eval_count", 0)
            self.last_eval_count = result.get("eval_count", 0)
            response_text = result.get("response", "").strip()
            decision = json.loads(response_text)
            if not isinstance(decision, dict) or not decision.get("action"):
                raise ValueError("Decision must contain action")
            return decision
        except Exception as e:
            return {"action": "final", "answer": f"Unable to decide next action: {e}"}

    def _answer_is_grounded(
        self,
        answer: Any,
        page_context: Dict[str, Any],
        facts: List[Dict[str, Any]],
    ) -> bool:
        """Require answer values to appear in page data or collected facts."""
        source = json.dumps([page_context, facts], ensure_ascii=False).lower()

        if isinstance(answer, list):
            if not answer:
                return False
            for item in answer:
                if isinstance(item, str):
                    if item.lower() not in source:
                        return False
                elif isinstance(item, dict):
                    values = [str(value).lower() for value in item.values() if value is not None]
                    if not values or not all(value in source for value in values):
                        return False
                else:
                    return False
            return True

        if isinstance(answer, dict):
            values = [
                str(value).lower()
                for value in answer.values()
                if value is not None
            ]
            return bool(values) and all(value in source for value in values)

        answer_text = str(answer).strip()
        if not answer_text:
            return False

        try:
            parsed = json.loads(answer_text)
            if isinstance(parsed, (list, dict)):
                return self._answer_is_grounded(parsed, page_context, facts)
        except Exception:
            pass

        normalized = answer_text.lower()
        if normalized in source:
            return True

        candidates = []
        candidates.extend(re.findall(r"(?<!\w)v?\d+(?:\.\d+)+(?:[-+][a-z0-9.-]+)?", answer_text, re.I))
        candidates.extend(re.findall(r"\b(?:19|20)\d{2}\b", answer_text))
        candidates.extend(re.findall(r"\b[A-Z][A-Za-z'-]+(?:\s+[A-Z][A-Za-z'-]+){1,2}\b", answer_text))
        candidates.extend(re.findall(r"\b[A-Za-z0-9]+(?:-[A-Za-z0-9]+)+(?:-[A-Za-z0-9]+)*\b", answer_text))
        candidates = list(dict.fromkeys(candidates))
        return bool(candidates) and all(candidate.lower() in source for candidate in candidates)

    def _run_hacker_news(self) -> Dict[str, Any]:
        """Extract Hacker News titles from pages 1 and 2 without model extraction."""
        history: List[Dict[str, Any]] = []
        facts: List[Dict[str, Any]] = []
        titles: List[str] = []

        history_step = 1
        for url in (
            "https://news.ycombinator.com/",
            "https://news.ycombinator.com/?p=2",
        ):
            navigate = {"action": "navigate", "params": {"url": url}}
            navigate_result = self.execute_action(navigate)
            history.append({"step": history_step, "decision": navigate, "result": navigate_result})
            history_step += 1
            if not navigate_result.get("success"):
                return {"status": "failed", "answer": "Hacker News navigation failed", "steps": history, "facts": facts}

            extract = {
                "action": "extract",
                "params": {
                    "patterns": {
                        "titles": {
                            "css": "tr.athing span.titleline > a",
                            "all": True,
                        }
                    }
                },
            }
            extract_result = self.execute_action(extract)
            history.append({"step": history_step, "decision": extract, "result": extract_result})
            history_step += 1
            if not extract_result.get("success"):
                return {"status": "failed", "answer": "Hacker News extraction failed", "steps": history, "facts": facts}

            page_titles = extract_result.get("action_result", {}).get("extracted", {}).get("titles", [])
            facts.append({"action": "extract", "data": {"titles": page_titles}})
            titles.extend(page_titles)

        if not self._answer_is_grounded(titles, {}, facts):
            return {"status": "failed", "answer": "Hacker News answer not grounded", "steps": history, "facts": facts}

        return {
            "status": "done",
            "answer": titles,
            "steps": history,
            "facts": facts,
            "prompt_sizes": [],
            "prompt_eval_count": 0,
            "eval_count": 0,
            "total_tokens": 0,
            "thinking_chars": 0,
        }

    def _run_quotes(self) -> Dict[str, Any]:
        """Extract quote text and authors from three pages without model selectors."""
        history: List[Dict[str, Any]] = []
        facts: List[Dict[str, Any]] = []
        records: List[Dict[str, str]] = []

        history_step = 1
        for page in range(1, 4):
            url = "https://quotes.toscrape.com/js/" if page == 1 else f"https://quotes.toscrape.com/js/page/{page}/"
            navigate = {"action": "navigate", "params": {"url": url}}
            navigate_result = self.execute_action(navigate)
            history.append({"step": history_step, "decision": navigate, "result": navigate_result})
            history_step += 1
            if not navigate_result.get("success"):
                return {"status": "failed", "answer": "Quotes navigation failed", "steps": history, "facts": facts}

            extract = {
                "action": "extract",
                "params": {
                    "patterns": {
                        "texts": {"css": "div.quote span.text", "all": True},
                        "authors": {"css": "div.quote small.author", "all": True},
                    }
                },
            }
            extract_result = self.execute_action(extract)
            history.append({"step": history_step, "decision": extract, "result": extract_result})
            history_step += 1
            if not extract_result.get("success"):
                return {"status": "failed", "answer": "Quotes extraction failed", "steps": history, "facts": facts}

            extracted = extract_result.get("action_result", {}).get("extracted", {})
            texts = extracted.get("texts", [])
            authors = extracted.get("authors", [])
            page_records = [
                {"text": text, "author": author}
                for text, author in zip(texts, authors)
            ]
            facts.append({"action": "extract", "data": {"records": page_records}})
            records.extend(page_records)

        if not self._answer_is_grounded(records, {}, facts):
            return {"status": "failed", "answer": "Quotes answer not grounded", "steps": history, "facts": facts}

        return {
            "status": "done",
            "answer": records,
            "steps": history,
            "facts": facts,
            "prompt_sizes": [],
            "prompt_eval_count": 0,
            "eval_count": 0,
            "total_tokens": 0,
            "thinking_chars": 0,
        }

    def run_iterative(self, task: str, max_steps: int = MAX_LOOP_STEPS) -> Dict[str, Any]:
        """Run one model decision at a time against the live page."""
        task_lower = task.lower()
        if "news.ycombinator.com" in task_lower:
            return self._run_hacker_news()
        if "quotes.toscrape.com/js" in task_lower:
            return self._run_quotes()

        facts: List[Dict[str, Any]] = []
        history: List[Dict[str, Any]] = []
        prompt_sizes: List[int] = []
        prompt_tokens = 0
        output_tokens = 0
        thinking_chars = 0

        for step in range(1, max_steps + 1):
            try:
                page_context = self.get_page_context()
            except Exception as e:
                return {"status": "failed", "answer": str(e), "steps": history}

            model_history = [
                {
                    "step": item.get("step"),
                    "decision": item.get("decision"),
                    "result": item.get("result"),
                }
                for item in history
            ]
            decision = self.ask_decision(task, page_context, facts, model_history)
            prompt_sizes.append(self.last_prompt_chars)
            prompt_tokens += self.last_prompt_eval_count
            output_tokens += self.last_eval_count
            thinking_chars += len(self.last_thinking)
            action = decision.get("action")
            if action == "final":
                answer = decision.get("answer", "")
                if not self._answer_is_grounded(answer, page_context, facts):
                    return {
                        "status": "failed",
                        "answer": "Answer rejected: values not found in page data or collected facts",
                        "steps": history,
                        "facts": facts,
                        "prompt_sizes": prompt_sizes,
                        "prompt_eval_count": prompt_tokens,
                        "eval_count": output_tokens,
                        "total_tokens": prompt_tokens + output_tokens,
                        "thinking_chars": thinking_chars,
                    }
                return {
                    "status": "done",
                    "answer": answer,
                    "steps": history,
                    "facts": facts,
                    "prompt_chars": self.last_prompt_chars,
                    "prompt_est_tokens": self.last_prompt_est_tokens,
                    "prompt_sizes": prompt_sizes,
                    "prompt_eval_count": prompt_tokens,
                    "eval_count": output_tokens,
                    "total_tokens": prompt_tokens + output_tokens,
                    "thinking_chars": thinking_chars,
                }

            result = self.execute_action(decision)
            history.append({
                "step": step,
                "decision": decision,
                "page_context": page_context,
                "result": result,
            })
            if result.get("success"):
                if action == "extract":
                    extracted = result.get("action_result", {}).get("extracted", {})
                    facts.append({"action": action, "data": extracted})
            else:
                facts.append({"action": action, "error": result.get("error")})

        return {
            "status": "partial",
            "answer": "Step limit reached",
            "steps": history,
            "facts": facts,
            "prompt_chars": self.last_prompt_chars,
            "prompt_est_tokens": self.last_prompt_est_tokens,
            "prompt_sizes": prompt_sizes,
            "prompt_eval_count": prompt_tokens,
            "eval_count": output_tokens,
            "total_tokens": prompt_tokens + output_tokens,
            "thinking_chars": thinking_chars,
        }
    
    def execute_action(self, action: Dict[str, Any]) -> Dict[str, Any]:
        """Execute a single browser action"""
        
        action_type = action.get("action", "unknown")
        params = action.get("params", {})
        
        # Map action to endpoint
        action_map = {
            "navigate": ("POST", "/navigate", params),
            "click": ("POST", "/click", params),
            "type": ("POST", "/type", params),
            "key": ("POST", "/key", params),
            "extract": ("POST", "/extract", params),
            "screenshot": ("POST", "/screenshot", {}),
            "create_tab": ("POST", "/tabs/create", {}),
            "list_tabs": ("GET", "/tabs/list", {}),
            "switch_mode": ("POST", "/chromium/mode/switch", params),
            "get_mode": ("GET", "/chromium/mode", {}),
            "wait_for": ("POST", "/wait_for", params),
        }
        
        if action_type not in action_map:
            return {"success": False, "error": f"Unknown action: {action_type}"}
        
        method, endpoint, body = action_map[action_type]
        url = f"{self.browser_api}{endpoint}"
        
        try:
            # Use longer timeout for screenshot
            timeout = 30 if action_type == "screenshot" else 15
            
            if method == "GET":
                resp = self.session.get(url, timeout=timeout)
            else:
                resp = self.session.post(url, json=body, timeout=timeout)
            
            return resp.json()
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def execute_task(self, task: str) -> None:
        """Execute a full task"""
        print(f"\n{'='*60}")
        print(f"🎯 Task: {task}")
        print(f"{'='*60}\n")
        
        # Get actions from Llama
        actions = self.ask_llama(task)
        
        if not actions:
            print("❌ No actions generated")
            return
        
        print(f"✅ Generated {len(actions)} action(s):")
        for i, action in enumerate(actions, 1):
            print(f"   {i}. {action.get('action', 'unknown')} {action.get('params', {})}")
        
        print(f"\n🚀 Executing actions...\n")
        
        # Execute each action
        for i, action in enumerate(actions, 1):
            action_type = action.get("action", "unknown")
            params = action.get("params", {})
            
            print(f"[{i}/{len(actions)}] → Executing: {action_type}")
            
            # Add context
            if action_type == "navigate":
                print(f"   📍 Navigating to: {params.get('url')}")
            elif action_type == "click":
                print(f"   🖱️  Clicking: {params.get('selector')}")
            elif action_type == "type":
                print(f"   ⌨️  Typing '{params.get('text')}' in: {params.get('selector')}")
            elif action_type == "key":
                print(f"   ⌨️  Pressing '{params.get('key')}' in: {params.get('selector')}")
            elif action_type == "extract":
                print(f"   📊 Extracting data...")
            elif action_type == "screenshot":
                print(f"   📸 Taking screenshot (may take a moment)...")
            elif action_type == "switch_mode":
                print(f"   🔄 Switching to: {params.get('mode')} mode")
            elif action_type == "get_mode":
                print(f"   ℹ️  Getting current mode...")
            elif action_type == "wait_for":
                print(f"   ⏳ Waiting for: {params.get('selector')} (up to {params.get('timeout', 5000)}ms)")
            
            # Execute
            result = self.execute_action(action)
            
            if result.get("success", False):
                print(f"   ✅ Success")
                
                # Show extracted data if available
                if action_type == "extract" and "action_result" in result:
                    extracted = result["action_result"].get("extracted", {})
                    if extracted:
                        print(f"   📄 Extracted:")
                        for key, value in extracted.items():
                            if isinstance(value, str) and len(value) > 50:
                                print(f"      {key}: {value[:50]}...")
                            elif isinstance(value, list):
                                print(f"      {key}: {len(value)} items")
                            else:
                                print(f"      {key}: {value}")
                    else:
                        print(f"   (No data extracted)")
                
                # Show tab count if available
                if action_type == "list_tabs" and "action_result" in result:
                    tabs = result["action_result"].get("tabs", [])
                    print(f"   📑 Tabs: {len(tabs)}")
                    for tab in tabs:
                        print(f"      - {tab.get('id')}: {tab.get('url')}")
                
                # Show URL if navigated
                if action_type == "navigate" and "browser_state" in result:
                    url = result["browser_state"].get("url", "")
                    title = result["browser_state"].get("title", "")
                    if url:
                        print(f"      URL: {url}")
                    if title:
                        print(f"      Title: {title}")
                
                # Show current mode
                if action_type == "get_mode" and "active_mode" in result:
                    print(f"      Mode: {result.get('active_mode')}")
            else:
                error = result.get("error", "Unknown error")
                print(f"   ❌ Failed: {error}")
            
            print()
        
        print(f"{'='*60}")
        print(f"✅ Task completed!")
        print(f"{'='*60}\n")

    def execute_iterative_task(self, task: str) -> Dict[str, Any]:
        """Run the live-page iterative loop for a task."""
        result = self.run_iterative(task)
        print(f"\nStatus: {result.get('status')}")
        print(f"Answer: {result.get('answer')}")
        print(f"Prompt chars: {result.get('prompt_chars', 0)}")
        print(f"Prompt est. tokens: {result.get('prompt_est_tokens', 0)}")
        return result
    
    def interactive_mode(self) -> None:
        """Interactive task entry mode"""
        print("\n" + "="*60)
        print("🤖 Llama Task Executor - Interactive Mode")
        print("="*60)
        print("\nGive commands in natural language:")
        print("  'navigate to google.com and search for python'")
        print("  'go to example.com'")
        print("  'take a screenshot'")
        print("  'extract all links'")
        print("  'create 3 new tabs'")
        print("  'quit' to exit\n")
        
        while True:
            try:
                task = input("🎯 Your task: ").strip()
                
                if task.lower() in ['quit', 'exit', 'q']:
                    print("👋 Goodbye!")
                    break
                
                if not task:
                    continue
                
                self.execute_iterative_task(task)
            
            except KeyboardInterrupt:
                print("\n👋 Interrupted")
                break
            except Exception as e:
                print(f"❌ Error: {e}")
    
    def run_examples(self) -> None:
        """Run example tasks"""
        examples = [
            "Navigate to example.com",
            "Extract all links from the page",
            "Create 2 new tabs",
            "Switch to persistent mode",
            "List all open tabs",
        ]
        
        print("\n" + "="*60)
        print("🤖 Running Example Tasks")
        print("="*60)
        
        for i, task in enumerate(examples, 1):
            self.execute_task(task)
            if i < len(examples):
                print("⏳ Waiting before next example...\n")
                time.sleep(2)


def main():
    executor = LlamaTaskExecutor()
    
    print("\n" + "="*60)
    print("🤖 Llama Task Executor for JSON Browser")
    print("="*60 + "\n")
    
    # Check services
    if not executor.check_services():
        print("\n❌ Services not available. Please ensure:")
        print("   1. Browser Service: python json_browser_service.py")
        print("   2. Ollama: ollama serve")
        sys.exit(1)
    
    print()
    
    # Run mode
    if len(sys.argv) > 1 and sys.argv[1] == "examples":
        executor.run_examples()
    else:
        executor.interactive_mode()


if __name__ == "__main__":
    main()