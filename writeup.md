# Design Notes

## Why I Built It This Way

I kept the agent intentionally small and transparent so every stage—planning, tool execution, error recovery, and synthesis—is easy to inspect. Running `Qwen/Qwen2.5-1.5B-Instruct` locally avoids paid API keys and works without any pre-packaged dataset, while live DuckDuckGo search grounds answers in current web snippets.

For safety and reliability, I avoided `eval()` for math in favor of an explicit AST visitor that only allows basic numeric operators and bounds exponent/result sizes. I also added a JSON extractor and a deterministic fallback plan so a malformed model response never crashes the run.

## Limitations

- **Small local model:** A 1.5B-parameter model is fast to experiment with, but it can occasionally produce awkward phrasing, loose JSON, or over-interpret short search snippets.
- **Single recovery path:** Right now, search failure recovery cleans punctuation and retries once rather than re-asking the model to reformulate the query or try an alternative source.
- **Fixed two-step structure:** Planning is constrained to one search step and one calculator step, which fits simple research prompts better than multi-hop investigations.

## What I Would Improve Next

- Add unit tests for `evaluate_math`, `parse_json_object`, and `execute_search_with_recovery` using mocked search responses.
- Allow dynamic step counts so multi-part questions can run extra searches or comparisons when needed.
- Fetch and summarize full page text for top results instead of relying only on search snippets.
