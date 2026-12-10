# Night Watch

Real-time fraud rule engine for the Byte City AI Hackathon preliminary (RUET CSE Fest 2K27).

## Endpoints
- `GET /` shows a landing page with a live demo
- `GET /health` returns `{"status":"ok"}`
- `POST /decide` takes one event and returns the decision

## How it works
| File | Role |
|---|---|
| `app/validate.py` | Request validation and error codes |
| `app/sessions.py` | One state per night: ordering, duplicates, gap timeout |
| `app/engine.py` | Ledger, holds, freezes, analyst verdicts, decision pipeline |
| `app/features.py` | Features and built-in facts |
| `app/rules.py` | Operators, conditions and outcome combination |
| `app/compiler.py` | Translates each English rule into the rule language with an LLM |

Only rule texts are sent to the model. The model's output is checked strictly and cached.
A ruleset is translated in one request. A rule that is not ready in time stays off while
its translation is retried, so the rest of the night keeps working.
Decisions themselves are computed by deterministic code.

When several rules match, the most severe decision wins (decline, then hold, then approve)
and reason codes follow evaluation order without repeats.

State is held in memory, so the service runs as a single process.

## Setup
```bash
pip install -r requirements.txt
```

Environment variables:

| Name | Meaning | Default |
|---|---|---|
| `LLM_API_KEY` | API key for an OpenAI-compatible endpoint | required |
| `LLM_BASE_URL` | Endpoint | `https://api.groq.com/openai/v1` |
| `LLM_FALLBACK_API_KEY`, `LLM_FALLBACK_BASE_URL`, `LLM_FALLBACK_MODEL` | Optional second provider | unset |
| `LLM_MODELS` | Models to try, in order | `openai/gpt-oss-120b,openai/gpt-oss-20b,qwen/qwen3.8-27b` |

## Run
```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

## Test
```bash
python tests/test_behaviour.py
python tests/test_edge_cases.py
python tests/replay.py path/to/Night_Watch_Night_0.json
python tests/live.py https://host path/to/Night_Watch_Night_0.json
python tests/live_wording.py https://host
python tests/live_load.py https://host 5
```

## Tech stack
Python, FastAPI, Uvicorn, HTTPX

## AI tools used
- Claude Code (Anthropic): coding assistant
- OpenAI gpt-oss and Qwen models served by Groq: rule translation at run time

## Credits
[FastAPI](https://fastapi.tiangolo.com/), [Uvicorn](https://www.uvicorn.org/),
[HTTPX](https://www.python-httpx.org/)
