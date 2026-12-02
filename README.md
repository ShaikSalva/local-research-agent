# Local Research Agent

A lightweight command-line agent that takes a research goal, prints a two-step plan before running tools, queries live web results and a safe arithmetic calculator, recovers from a simulated search failure, and writes a Markdown report alongside a JSON execution trace.

## Project Files

- `agent.py` — main CLI entrypoint, planner, tools, recovery logic, and report generator
- `requirements.txt` — required Python packages
- `architecture.mmd` — Mermaid diagram of the control flow and components
- `sample_transcripts.md` — example run logs (replace with your own runs before submitting)
- `writeup.md` — short engineering notes on trade-offs, limits, and next steps

## Setup

1. Install **Python 3.10 or 3.11**.
2. Open the repository in VS Code (or your preferred editor).
3. Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   source .venv/bin/activate   # On Windows: .venv\Scripts\activate
   ```
4. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

## Running the Agent

Run with a custom goal:
```bash
python agent.py --goal "Research three recent developments in AI and summarize them."
```

Test failure recovery on the first search call:
```bash
python agent.py --goal "Research three recent developments in AI and summarize them." --demo-failure
```

## Notes & Limitations

- **First run download:** The default model (`Qwen/Qwen2.5-1.5B-Instruct`) is downloaded from Hugging Face on first run and requires several gigabytes of disk space and an internet connection.
- **Hardware:** Running locally on a CPU works, but generation will be noticeably slower than on a GPU.
- **Live web data:** Search results require internet access and can be noisy or incomplete; always verify key claims against the cited links.
