# PRD Workbench · Execution Code Only

[中文](README.md) | **English**

One PRD in, two deliverables out: **functional test cases that import into XMind**, and a **self-contained swimlane diagram as a single HTML file**.

This package contains **no real business data** — apart from one fictional example under `demo/`, there are no customer PRDs and no historical artifacts. Bring your own input.

> **Language note:** the program itself, its prompts, and all generated artifacts (test cases, swimlane labels) are **Chinese-only** today. This English README is the documentation layer, so non-Chinese readers can understand what the tool does and how to run it. An English prompt template and an English output mode are planned, not shipped — please do not expect English output yet.

## See it running

No setup needed — open the live demo: <https://pwm0npxqdo.doubao.link/app/app_17kq4242z3t>

Everything there was generated from one fictional PRD, not a mockup: switch between branch tabs in the swimlane, click a decision node to jump to its branch, expand any test case to see precondition, steps and expected result.

## What the output looks like

The two screenshots below are **real renders, not mockups**. The input was a fictional PRD ([`demo/pet-boarding-prd.md`](demo/pet-boarding-prd.md)) for a pet-boarding booking flow; everything was produced by the program.

![Swimlane overview](demo/pet-boarding-swimlane.svg)

The overview is wide — click it to zoom into all 12 steps. The crop below shows the detail of the same render.

![Swimlane detail](demo/overview.svg)

The yellow warnings in the diagram mark contradictions inside the PRD (deposit ratio, final-payment timing, missing overdue pricing). The tool does not pick a side: it lists the conflicts for a human to decide, and the test-case side emits a separate `-issues.md` with the same content.

## How it works

```
read document  →  read images  →  generate test cases  →  generate swimlane  →  artifacts
```

| Stage | Implementation |
|---|---|
| Read document | `.docx` is parsed precisely through OOXML; `w:strike` / `w:dstrike` are marked as scrapped content. `.txt` / `.md` / pasted text rely on front-end marking. When strikethrough cannot be determined, the output says so explicitly instead of guessing. |
| Read images | With `LLM_VISION_MODEL` configured, whiteboard screenshots are sent to a multimodal model alongside the swimlane request and become the first source of the skeleton; without it the image is skipped and the artifact is labelled "not read". |
| Generate test cases | A single call produces both XMind 2020+ native `content.json` and XMind 8 compatible `content.xml`; structure is fixed as module → sub-module → case → precondition/steps/expected result. **Contradictions and hard gaps in the PRD never enter the case body — they go into a separate "to be confirmed" list** (yellow box on the page plus `-issues.md`). |
| Generate swimlane | Emits a `nodes.json` contract first, then the front end renders a self-contained HTML; multiple branches become tabs automatically; works offline. |
| Artifact lifecycle | 12-hour retention with automatic cleanup; single-account password login; an optional browser extension can post through a token bridge. |

## Quick start

```bash
python3 setup.py            # set the login password, writes CG_PASSWORD_HASH into .env
cp .env.example .env        # fill LLM_API_KEY / LLM_BASE_URL / LLM_MODEL
set -a && . ./.env && set +a
python3 app.py              # defaults to 127.0.0.1:3000
```

Open `http://127.0.0.1:3000`. The model side only needs to speak the OpenAI protocol — switching vendors, or pointing at a local vLLM/Ollama, is an environment-variable change.

**Bringing your own model API: see [`docs/byo-model.md`](docs/byo-model.md)** — per-vendor settings, base_url normalisation rules, and fixes for the four most common errors.

## Configuration

| Variable | Default | Notes |
|---|---|---|
| `LLM_API_KEY` | empty | Server-side only, never sent to the browser |
| `LLM_BASE_URL` | `https://api.deepseek.com` | Any OpenAI-compatible endpoint |
| `LLM_MODEL` | `deepseek-chat` | Text model name |
| `LLM_VISION_MODEL` | empty | Multimodal model; leave empty and the swimlane step will not read images |
| `LLM_REASONING_EFFORT` | `max` | Reasoning effort; ignore for non-reasoning models |
| `CG_USER` / `CG_PASSWORD_HASH` | `admin` / empty | Single account; web login is disabled while the hash is empty |
| `CG_BIND` / `CG_PORT` | `127.0.0.1` / `3000` | Listens on localhost by default |
| `CG_DEMO_USER` / `CG_DEMO_DAILY_RUNS` | `demo` / `3` | Optional guest account with its own password and quota |

## Layout

```
app.py                  # server: routing, auth, document parsing, case generation, artifacts, cleanup
swimlane.py             # swimlane: PRD → flows structure → self-contained HTML (layout + self-check)
static/index.html       # single-page front end
extension/              # optional: browser extension for Lark/Feishu, grabs page body and board screenshots; not required
lib/schema_validator.js # flows contract v0.2 validation (node lib/schema_validator.js <file.json>)
docs/swimlane-contract-v0.2.md  # current swimlane data contract
docs/prompt-template-v0.1.md    # early design record, deprecated, do not implement against it
tests/smoke.py          # offline regression tests, no network, no model calls
setup.py                # password hash generator
tools/scan_sensitive.py # pre-commit sensitive-data scan (used in development)
```

After changing code, run these two first — neither needs network:

```bash
python3 tests/smoke.py                 # structural invariants: normalize, render, self-check, both XMind formats
node lib/schema_validator.js out.json  # contract check; errors are hard failures, warnings are risks
```

## Design trade-offs

- **Zero third-party dependencies**: Python standard library only — copy and run, no pip, no virtualenv. The cost is that HTTP, auth and XML generation are all hand-written.
- **Strikethrough is a hard constraint**: if a scrapped requirement turns into a test case, every later review is built on the wrong requirement. When it cannot be determined, the output says so instead of passing silently.
- **Conflicts are never silent**: the swimlane diagram writes gaps and contradictions into `warns`; test cases write internal PRD contradictions into `issues`, generate against the more conservative wording, and quote both sides for a human to adjudicate. The tool does not make product decisions, and does not silently pick one reading.
- **Contract first**: the swimlane schema is defined before rendering, so swapping the model does not deform the artifact.

## Boundaries

- No sample business data is included; for a first smoke test, prepare a PRD you are allowed to share.
- Single-account password login — this is not multi-tenant. If you expose it, add a reverse proxy and HTTPS yourself.
- `tools/scan_sensitive.py` is a pre-commit self-check; `denylist.txt` is git-ignored and exists only locally.

## Where it runs, whose model it uses

**On your machine.** It listens on `127.0.0.1:3000` by default, and artifacts (`.xmind`, `.html`) are downloaded straight to your local disk through the browser. No hosted service, no cloud vendor dependency. If you need remote access, prepare the machine and add a reverse proxy plus HTTPS — that is your call.

**Bring your own model.** The tool ships with no quota. Use your own `LLM_API_KEY` against a vendor API, or point `LLM_BASE_URL` at your own agent or gateway — anything that exposes an OpenAI-compatible `/chat/completions` works, including local vLLM, Ollama and self-hosted services.

**Any document source.** Lark/Feishu, Yuque, Confluence, or a locally exported `.docx` work best (exact per-character strikethrough detection); you can also paste the body directly. The bundled browser extension is Lark-specific and optional.

## License

MIT, see `LICENSE`.
