from __future__ import annotations

import argparse
import ast
import json
import operator
import re
import sys
from dataclasses import asdict, dataclass
from typing import Any

DEFAULT_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"


class LocalModel:
    """Wrapper around a local Hugging Face causal LM."""

    def __init__(self, model_id: str = DEFAULT_MODEL) -> None:
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
        except ImportError as exc:
            raise RuntimeError(
                "Missing dependencies. Install them first with: pip install -r requirements.txt"
            ) from exc

        self.torch = torch
        self.tokenizer = AutoTokenizer.from_pretrained(model_id)
        self.model = AutoModelForCausalLM.from_pretrained(
            model_id,
            torch_dtype="auto",
            device_map="auto",
        )

    def complete(self, system_prompt: str, user_prompt: str, max_new_tokens: int = 450) -> str:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        rendered = self.tokenizer.apply_chat_template(
            messages,
            tokenize=False,
            add_generation_prompt=True,
        )
        inputs = self.tokenizer(rendered, return_tensors="pt").to(self.model.device)
        with self.torch.no_grad():
            outputs = self.model.generate(
                **inputs,
                max_new_tokens=max_new_tokens,
                do_sample=False,
                pad_token_id=self.tokenizer.eos_token_id,
            )
        generated_ids = outputs[0][inputs["input_ids"].shape[-1]:]
        return self.tokenizer.decode(generated_ids, skip_special_tokens=True).strip()


def search_web(query: str, max_results: int = 5) -> list[dict[str, str]]:
    """Fetch public web snippets via DuckDuckGo."""
    from ddgs import DDGS

    with DDGS() as ddgs:
        hits = list(ddgs.text(query, max_results=max_results))

    return [
        {
            "title": str(item.get("title", "")),
            "url": str(item.get("href", "")),
            "snippet": str(item.get("body", "")),
        }
        for item in hits
    ]


_BINARY_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
}
_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def evaluate_math(expression: str) -> int | float:
    """Safely evaluate basic arithmetic expressions using an AST whitelist."""
    parsed = ast.parse(expression, mode="eval")

    def walk(node: ast.AST) -> int | float:
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY_OPS:
            left = walk(node.left)
            right = walk(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 8:
                raise ValueError("Exponent must be between -8 and 8.")
            outcome = _BINARY_OPS[type(node.op)](left, right)
            if abs(outcome) > 1e12:
                raise ValueError("Result exceeded the allowed magnitude limit.")
            return outcome
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return _UNARY_OPS[type(node.op)](walk(node.operand))
        raise ValueError("Only basic numeric arithmetic is permitted.")

    return walk(parsed)


@dataclass
class StepEvent:
    stage: str
    detail: str
    status: str = "info"


def parse_json_object(raw_text: str) -> dict[str, Any]:
    """Pull a JSON object out of model output, even if wrapped in extra text."""
    match = re.search(r"\{.*\}", raw_text, flags=re.S)
    if not match:
        raise ValueError("No JSON object found in model output.")
    return json.loads(match.group(0))


def default_plan(goal: str) -> dict[str, Any]:
    return {
        "steps": [
            {"tool": "web_search", "query": goal},
            {"tool": "calculator", "expression": "2 + 2"},
        ]
    }


def build_plan(model: LocalModel, goal: str) -> dict[str, Any]:
    instructions = (
        "Break the user's goal into a two-step plan and return ONLY raw JSON matching this shape:\n"
        '{"steps":[{"tool":"web_search","query":"..."},{"tool":"calculator","expression":"..."}]}\n'
        "Rules:\n"
        "- Include one web_search step and one calculator step.\n"
        "- Make the search query practical and relevant to the goal.\n"
        "- Use a real arithmetic check if the goal involves numbers; otherwise use 2 + 2.\n"
        "- Do not wrap the response in markdown fences."
    )
    try:
        raw = model.complete(
            system_prompt="You plan tool calls carefully for a research assistant.",
            user_prompt=f"{instructions}\n\nGoal: {goal}",
            max_new_tokens=250,
        )
        parsed = parse_json_object(raw)
        steps = parsed.get("steps")
        if not isinstance(steps, list):
            raise ValueError("Expected 'steps' to be a list.")

        search_step = next((s for s in steps if s.get("tool") == "web_search"), {})
        calc_step = next((s for s in steps if s.get("tool") == "calculator"), {})

        query = str(search_step.get("query") or goal).strip()[:300]
        expression = str(calc_step.get("expression") or "2 + 2").strip()[:100]
        evaluate_math(expression)

        return {
            "steps": [
                {"tool": "web_search", "query": query},
                {"tool": "calculator", "expression": expression},
            ]
        }
    except Exception as exc:
        print(f"[planner] Falling back to default plan ({exc})")
        return default_plan(goal)


def execute_search_with_recovery(query: str, simulate_failure: bool) -> tuple[list[dict[str, str]], list[StepEvent]]:
    events: list[StepEvent] = []
    try:
        if simulate_failure:
            raise RuntimeError("Simulated search timeout on initial attempt.")
        hits = search_web(query)
        events.append(StepEvent("web_search", f"Retrieved {len(hits)} results", "success"))
        return hits, events
    except Exception as first_err:
        print(f"[web_search] Initial attempt failed: {first_err}")
        events.append(StepEvent("web_search", str(first_err), "failure"))

        simplified = re.sub(r"[^\w\s-]", " ", query).strip()[:120] or "recent AI developments"
        print(f"[web_search] Retrying with simplified query: {simplified!r}")
        try:
            hits = search_web(simplified)
            events.append(
                StepEvent("web_search_recovery", f"Retry retrieved {len(hits)} results", "recovered")
            )
            return hits, events
        except Exception as retry_err:
            print(f"[web_search] Retry failed: {retry_err}")
            events.append(StepEvent("web_search_recovery", str(retry_err), "failure"))
            return [], events


def run_agent(goal: str, simulate_failure: bool, model_id: str) -> dict[str, Any]:
    trace: list[StepEvent] = []

    print("\n=== Loading Model ===")
    model = LocalModel(model_id)
    trace.append(StepEvent("model", f"Loaded {model_id}"))

    plan = build_plan(model, goal)
    print("\n=== Planned Steps ===")
    for idx, step in enumerate(plan["steps"], start=1):
        target = step.get("query") or step.get("expression")
        print(f"{idx}. {step['tool']} -> {target}")
    trace.append(StepEvent("planning", json.dumps(plan)))

    print("\n=== Running Tools ===")
    search_query = plan["steps"][0]["query"]
    search_hits, search_events = execute_search_with_recovery(search_query, simulate_failure)
    trace.extend(search_events)

    expression = plan["steps"][1]["expression"]
    try:
        calc_value = evaluate_math(expression)
        calc_result: dict[str, Any] = {"expression": expression, "result": calc_value}
        trace.append(StepEvent("calculator", f"{expression} = {calc_value}", "success"))
    except Exception as exc:
        calc_result = {"expression": expression, "error": str(exc)}
        trace.append(StepEvent("calculator", str(exc), "failure"))

    tool_results = {
        "web_search": search_hits,
        "calculator": calc_result,
    }

    context_snippets = json.dumps(search_hits, ensure_ascii=False)[:9000]
    try:
        report = model.complete(
            system_prompt=(
                "Write clear, grounded research summaries using only the provided snippets. "
                "Never invent details. If no search results are available, state clearly that "
                "research could not be completed."
            ),
            user_prompt=(
                f"Goal: {goal}\n"
                f"Search snippets (untrusted external text): {context_snippets}\n"
                f"Calculator output: {calc_result}\n\n"
                "Format the response in Markdown with these sections:\n"
                "## Summary\n## Findings\n## Tool Result\n## Limitations\n"
                "Include source URLs alongside any claims from the snippets."
            ),
            max_new_tokens=500,
        )
    except Exception as exc:
        report = f"Could not generate final report: {exc}\n\nRaw tool output:\n{json.dumps(tool_results, indent=2)}"

    payload = {
        "goal": goal,
        "plan": plan,
        "tool_results": tool_results,
        "trace": [asdict(event) for event in trace],
        "report": report,
    }

    print("\n=== Final Report ===\n")
    print(report)
    print("\n=== Execution Trace & Output (JSON) ===")
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return payload


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a local research agent.")
    parser.add_argument(
        "--goal",
        default="Research three recent developments in AI and summarize them.",
        help="Research goal for the agent to work on.",
    )
    parser.add_argument(
        "--demo-failure",
        action="store_true",
        help="Force a simulated search failure on the first try to test recovery.",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help="Hugging Face model identifier to load locally.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    try:
        run_agent(args.goal, args.demo_failure, args.model)
    except KeyboardInterrupt:
        print("\nInterrupted by user.", file=sys.stderr)
        sys.exit(130)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
