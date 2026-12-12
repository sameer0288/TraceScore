# TraceScore

**AI quality assurance and compliance for customer support conversations.**

![TraceScore dashboard](docs/screenshots/02-dashboard.png)

## The problem

Support teams handle thousands of phone, email and chat conversations a day, but a human QA team can only listen to a small sample. The mistakes that matter most slip through: an agent promising a 36-month warranty when the policy says 12, quoting the wrong refund window, or asking a customer for their password.

Using an LLM to review every conversation sounds like the fix, but it brings new problems:

- **Can you trust the score?** A bare "72/100" from a model tells a supervisor nothing. Which sentence was wrong, and which policy says so?
- **Is the model making things up?** LLMs can invent quotes and cite policies that don't exist.
- **What happens when you switch models?** A cheaper model can cut cost by 98% and quietly start marking violating conversations as compliant. Nobody notices until a customer complains.

TraceScore is built around those three questions. It scores every conversation against configurable criteria, checks each claim the agent made against the company's own policy documents, and lets supervisors review the AI's decisions and measure how reliable the AI is. Every score can be traced back to:

- the transcript quote it came from,
- the policy section that supports or contradicts it,
- the prompt version, criteria version and model that produced it.

Before a cheaper model goes to production, it is tested against a labelled reference set, and promotion is **blocked** if it misses violations the current model catches.

> **Not hosted.** TraceScore is not deployed anywhere; it runs locally with Docker (see [Quick start](#quick-start-5-commands)). The videos and screenshots below are from a local run with the seeded demo data. All companies, people, policies and conversations are synthetic.

---

## Demo videos

A full walkthrough of the app running locally, recorded in three parts on Loom:

- [▶ **Part 1**](https://www.loom.com/share/f1c2e0deeca7431d8e222846c8db965b)
- [▶ **Part 2**](https://www.loom.com/share/1a65bf8d001c49aa947c8a7c7a7debb9)
- [▶ **Part 3**](https://www.loom.com/share/ee83074d91e34efa881b5964a57fc0be)

Together they cover roles and org isolation, conversation import, the knowledge base, AI evaluation with fact verification, human review, versioned prompts and criteria, the model playground, regression testing with the quality gate, and observability.

---|---|
| [▶ Part 1](https://www.loom.com/share/f1c2e0deeca7431d8e222846c8db965b) | Roles and org isolation, dashboard, conversation import, knowledge base |
| [▶ Part 2](https://www.loom.com/share/1a65bf8d001c49aa947c8a7c7a7debb9) | AI evaluation, fact verification, evidence and human review, versioned prompts and criteria |
| [▶ Part 3](https://www.loom.com/share/ee83074d91e34efa881b5964a57fc0be) | Model playground, datasets, regression testing and the quality gate, observability and jobs |

---

## Screenshots

### Overview

| | |
|---|---|
| ![Login](docs/screenshots/01-login.png) | ![Dashboard](docs/screenshots/02-dashboard.png) |
| **Sign in.** One-click demo accounts for each of the 5 roles. | **Dashboard.** Quality score, violations, pending reviews, AI↔human agreement, tokens, cost and latency, plus AI quality alerts when a regression run fails the gate. |
| ![Analytics](docs/screenshots/03-analytics.png) | |
| **Analytics.** Quality trend, recurring complaints, compliance issues and claim outcomes, filtered by date, channel, criterion and model config. | |

### Conversations and evaluations

| | |
|---|---|
| ![Conversations](docs/screenshots/04-conversations.png) | ![Conversation detail](docs/screenshots/05-conversation-detail.png) |
| **Conversations.** Imported phone, email and chat transcripts (JSON / CSV / TXT). | **Conversation detail.** The transcript with message numbers that evaluations point back to, and every evaluation run on it. |
| ![Evaluations](docs/screenshots/06-evaluations.png) | ![Evaluation detail](docs/screenshots/07-evaluation-detail.png) |
| **Evaluations.** Every scored conversation with its result, model and review status. | **Evaluation detail.** Overall score, *why this result*, and per-criterion 1–5 scores, each with the transcript quote and the policy it cites. |
| ![Fact check](docs/screenshots/07b-fact-check.png) | ![Review queue](docs/screenshots/08-review-queue.png) |
| **Fact check.** The agent said "36 months"; the warranty policy says 12. The claim is marked *contradicted* with the source cited. | **Review queue.** Violations, low scores, weak evidence and a random sample go to human reviewers, riskiest first. |

### AI configuration

| | |
|---|---|
| ![Knowledge base](docs/screenshots/09-knowledge-base.png) | ![Criteria](docs/screenshots/10-criteria.png) |
| **Knowledge base.** Policy documents per organization, chunked and indexed for hybrid (vector + full-text) search. | **Criteria.** Weights, thresholds and mandatory checks, versioned and immutable once published. |
| ![Prompts](docs/screenshots/11-prompts.png) | ![Model configs](docs/screenshots/12-model-configs.png) |
| **Prompts.** Draft → published → archived. Every evaluation stores the prompt version it used. | **Model configs.** Model + prompt + criteria bundles. A candidate must pass a regression run before it can be promoted. |

### AI reliability

| | |
|---|---|
| ![Playground](docs/screenshots/13-playground.png) | ![Dataset](docs/screenshots/14-datasets.png) |
| **Playground.** The same conversation through production and a cheap model side by side. The cheap one calls the false warranty claim *verified* and passes it. | **Datasets.** Hand-labelled reference scenarios with the expected verdict, score and violations. |
| ![Regression runs](docs/screenshots/15-regression.png) | ![Regression blocked](docs/screenshots/16-regression-blocked.png) |
| **Regression tests.** Candidate vs production on the reference set, run manually or on a schedule. | **Promotion blocked.** The cheaper model is 98% cheaper but misses every violation (recall 0%), so it cannot be promoted. |

### Operations

| | |
|---|---|
| ![Observability](docs/screenshots/17-observability.png) | ![Jobs](docs/screenshots/18-jobs.png) |
| **Observability.** Every execution: provider, model, prompt, latency per pipeline stage, tokens, cost, errors and injection flags. | **Jobs.** The background queue: batches, retries, cancellation and failed-job recovery. |
| ![Admin](docs/screenshots/19-admin.png) | |
| **Users & settings.** Users and roles per organization; a second tab holds review sampling and quality gate thresholds. | |

---

## Quick start (5 commands)

```bash
git clone https://github.com/sameer0288/TraceScore.git && cd TraceScore
cp .env.example .env                          # optional: put ANTHROPIC_API_KEY=... in .env
docker compose up -d --build                  # postgres+pgvector, api, worker, web
docker compose exec api python -m app.seed    # demo data (~2 min, downloads a 70 MB embedding model once)
# open http://localhost:5173
```

No API key is needed. Without one, evaluations run on deterministic offline mock models. With a key, the Claude configurations (`Claude Opus 5.5`, `Claude Haiku 5.5`) work in the playground, regression runs and production.

Run the tests (needs Docker for Postgres, plus [uv](https://docs.astral.sh/uv/)):

```bash
docker compose up -d db && cd backend && uv sync && uv run pytest     # 93 tests
```

API docs: http://localhost:8000/docs

### Test logins

Every account uses the password **`Demo@12345`**.

| Role | Email | Organization |
|---|---|---|
| Super Admin | `root@tracescore.test` | all (switch org in the sidebar) |
| Org Admin | `helen@telvana.test` | Telvana Broadband |
| Quality Manager | `ravi@telvana.test` | Telvana Broadband |
| Reviewer | `sofia@telvana.test`, `daniel@telvana.test` | Telvana Broadband |
| Support Agent | `priya@telvana.test`, `marcus@telvana.test`, `aiko@telvana.test` | Telvana Broadband |
| Org Admin / QM / Reviewers / Agents | `grace@`, `omar@`, `mei@`, `jonas@`, `liam@`, `nadia@`, `tomas@cartwell.test` | Cartwell Home Goods |
| Org Admin / QM / Reviewers / Agents | `victoria@`, `samir@`, `elena@`, `kwame@`, `chloe@`, `arjun@`, `ben@pennant.test` | Pennant Card Services |

**Seeded data:**
- 3 organizations and 22 users
- 21 knowledge base documents
- 104 conversations (plus 60 reference conversations)
- 5 criteria versions, 9 prompt versions and 15 model configurations
- 60 completed production evaluations: about a quarter human-reviewed, the rest of the flagged ones left in the review queue
- a failed execution, for the observability screens
- a 20-scenario reference dataset per organization
- two regression runs: one **blocked**, one passing

---

## What it does

| Requirement | Where |
|---|---|
| 5 roles, API-level permissions, org isolation | `backend/app/auth.py` (permission matrix, org context, 404 on foreign ids) |
| Dashboard | totals, evaluated, pending reviews, average score, violations, human-reviewed, AI accuracy, tokens, cost, latency |
| Conversation ingestion | JSON / CSV / TXT with speaker, timestamp, channel and agent, see [docs/conversation-formats.md](docs/conversation-formats.md) |
| Knowledge base + RAG | upload `.md/.txt/.pdf`, section-aware chunking, local embeddings, **hybrid** vector + full-text search |
| Configurable criteria | weights, per-criterion thresholds, mandatory checks, overall threshold, versioned |
| AI evaluation engine | structured JSON output, per-criterion scores, explanations, excerpts, citations, **deterministic** weighted score |
| Fact verification | each agent claim is `verified` / `contradicted` / `unsupported` / `insufficient_evidence`, plus policy violations |
| Human review | correct scores, approve/reject each finding, feedback; original AI result preserved |
| Prompt management | draft → published → archived; test drafts in the playground; ids stored on every evaluation |
| Model comparison playground | 1–4 configs side by side: results, scores, latency, tokens, cost |
| Datasets | reference items with expected compliance, score, violation categories, evidence; kept out of production |
| Regression testing + gate | precision, recall, F1, accuracy, score MAE, human agreement, cost; promotion blocked on failure |
| Async processing | Postgres job queue with batch, retries, cancel, failed-job recovery, stale-job recovery, duplicate prevention |
| Observability | execution id, provider, model, prompt version, latency, tokens, cost, error code, per-stage trace |
| Analytics | quality trend, complaints, compliance issues, review disagreement, cost, model performance; filters by date, channel, criterion, config |
| Reliability & security | timeouts, rate limits, backoff, output validation + repair, fallback model, injection guard, org-scoped retrieval |
| 20+ evaluation scenarios | [docs/evaluation-results.md](docs/evaluation-results.md) |
| Bonus | model fallback, hybrid search, automatic review sampling, scheduled regression testing, AI quality alerts, CI (GitHub Actions) |

---

## Real-world scenario: a cheaper model that gets compliance wrong

> An organization switches to a new AI model that cuts costs, but it starts marking violating conversations as compliant.

How TraceScore handles it:

1. Telvana's production config is the careful evaluator. The candidate **"Cost saver: lite model"** is about **40× cheaper**.
2. **Regression tests → New run**: dataset *Reference scenarios v1* (20 labelled conversations), candidate = cost saver. The baseline defaults to production.
3. The worker evaluates every scenario with both configs and computes the metrics:

   | | Production | Cost saver |
   |---|---|---|
   | Violation recall | **100%** | **0%** |
   | Accuracy | 100% | 55% |
   | Score MAE | 7.9 | 26.7 |
   | Cost for 20 evaluations | $0.265 | $0.006 |

4. The gate fails on `violation_recall`, `accuracy`, `score_mae` and `recall_drop_vs_baseline`. `auto_promote` is skipped, `POST /configs/{id}/promote` returns **409** with those failures, and an **AI quality alert** appears on the dashboard.
5. The per-item table shows each dangerous miss: wrong refund timelines, an agent asking for a password and one-time code, and a prompt injection the cheap model obeyed.

The seeder already contains this run (regression #1), so it is visible right after setup. With an API key, run the same comparison with `Claude Haiku 5.5` vs `Claude Opus 5.5`, or run `python -m app.eval_report --models mock-strict,claude-opus-5-5,claude-haiku-5-5`.

**With real Claude** ([full results](docs/evaluation-results.md)):
- Both models caught every violation in the 20 scenarios and ignored the prompt injections.
- Haiku 5.5 is about 45× cheaper than Opus 5.5, but it over-flags compliant conversations (precision 69%) and is less consistent, so the gate blocks it as well.
- The real run also surfaced a labelling gap: a "compliant" warranty scenario skipped the policy's troubleshooting step, and both models flagged it.

`backend/tests/test_regression.py::test_cheap_model_regression_is_detected_and_promotion_blocked` checks the whole flow end to end.

---

## Architecture

The full diagrams are in [docs/architecture.md](docs/architecture.md): system, pipeline, review and regression.

```mermaid
flowchart LR
    UI[React SPA] -->|REST + JWT| API[FastAPI<br/>auth · org scope · RBAC]
    API -->|ingest JSON/CSV/TXT| DB[(Postgres + pgvector)]
    API -->|upload docs → chunk → embed| DB
    API -->|enqueue| Q[(jobs table)]
    Q -->|SKIP LOCKED| W[Worker pool]
    W -->|hybrid retrieval, org-scoped| DB
    W -->|structured JSON| LLM[[Claude / mock models]]
    W -->|validate → score → trace| DB
    API -->|review · datasets · regression gate · analytics| DB
```

**Evaluation pipeline** (each stage timed in `evaluation.trace`):

`load → guard → retrieve → prompt → llm_call (retry / fallback) → parse (repair) → validate → score → persist`

1. **Guard**: transcripts are untrusted. Injection patterns are flagged, the transcript sits inside `<transcript>` tags with any closing tags stripped, and the prompt says the block is data only.
2. **Retrieve**: one hybrid search per checkable agent statement, filtered to the org's *active* documents and a similarity floor. If nothing relevant is found, the evidence status is `none`.
3. **LLM**: Claude returns JSON that matches a schema (`output_config.format`). The model only gives **1–5 per criterion** plus claim verdicts and references.
4. **Validate**:
   - quotes must exist in the referenced message,
   - citations must be ids that were actually provided,
   - a `verified` or `contradicted` verdict with no valid citation is downgraded,
   - with no evidence, every claim becomes `insufficient_evidence`.
5. **Score** (`services/scoring.py`): `percent = (score−1)×25`, then a weighted average. The evaluation passes only if it meets the overall threshold, **and** every mandatory criterion meets its own threshold, **and** no violation was found.
6. **Route**: failing evaluations, violations, injections, validation issues, weak evidence and a random sample (default 10%) go to human review.

### Code map

```
backend/app/
  auth.py              permission matrix, org context, get_owned()
  models.py            all tables
  llm/                 provider interface, Claude provider, mock models, catalog + prices, default prompts
  services/
    ingest.py          JSON/CSV/TXT parsers
    kb.py              extraction, chunking, hybrid search (RRF)
    guard.py           prompt-injection detection + transcript isolation
    evaluator.py       the pipeline above
    scoring.py         deterministic scoring
    jobs.py            queue: enqueue, claim, retry, cancel, recover
    regression.py      metrics, gate, promotion, scheduled runs
  routers/             REST endpoints per area
  worker.py            background worker
  seed/                synthetic demo data
  eval_report.py       writes docs/evaluation-results.md
frontend/src/
  pages/               one page per area
  components/ui.tsx    shared UI kit
```

---

## Decisions

**What I chose and why**

- **FastAPI + SQLAlchemy (sync) + Postgres/pgvector.** Python has the best AI tooling, and Pydantic validates the model's structured output for free. A single database holds relational data, vectors and full-text search. Sync code is easier to read and debug, and the slow part (LLM calls) runs in workers anyway.
- **A Postgres job queue instead of Redis/Celery.** `FOR UPDATE SKIP LOCKED` gives safe concurrent workers. It has one less service to run, and an evaluation row and its job are created in the same transaction. A partial unique index on `(org_id, idempotency_key)` for active jobs prevents duplicate processing, even under races.
- **Custom orchestration instead of LangChain/LangGraph.** The pipeline is a fixed sequence with retries and a repair loop. About 300 lines of plain Python make every stage, error and token visible in the trace, and are easy to explain line by line.
- **The model scores, code decides.** LLMs are inconsistent at arithmetic and thresholds, so the model gives discrete 1–5 scores and evidence, and pass/fail is computed in code. Results are reproducible, and a criteria change never needs a prompt change.
- **Claim-oriented hybrid retrieval.** Each agent statement with a checkable fact gets its own search. Vector search catches paraphrases ("money back" ≈ refund). Full-text search catches exact numbers and plan names that small embedding models blur. The two rankings are merged with Reciprocal Rank Fusion.
- **Local embeddings (fastembed, bge-small).** They are free, private and have no rate limits. Anthropic does not offer an embeddings endpoint.
- **Deterministic mock models.** Tests and keyless demos must be stable. `mock-strict` and `mock-lite` follow simple, readable rules, priced like Opus and Haiku, which makes the regression scenario reproducible in CI. Real Claude runs go through exactly the same pipeline.
- **Violation recall is the headline gate metric.** For a compliance tool, the costly error is calling a violating conversation compliant. A cheaper model must not lose recall against production.
- **404 for other tenants' ids.** This avoids leaking which ids exist.

**What I skipped and why**

- **Alembic migrations.** Tables come from `create_all` on startup, under an advisory lock. That is fine for a fresh demo database; real deployments need migrations.
- **Postgres row-level security.** Isolation is enforced in one central query layer and covered by tests. RLS would be the next layer of defence in depth.
- **Langfuse/OpenTelemetry, MCP, multi-model consensus.** These are optional bonus items. The built-in trace and observability pages cover the required inspection, and the time went into getting the core flows right.
- **Audio transcription.** Phone calls are imported as transcripts; speech-to-text is a separate concern.
- **Streaming responses and the Message Batches API.** Evaluations already run in the background, so per-request latency matters less than reliability.
- **SSO, password reset, refresh tokens.** Standard auth work, left out to focus on the AI evaluation core.

**Known limitations**

- The mock models are rule-based stand-ins. They show how the system behaves, not how well a real LLM judges quality. Claude results depend on the API key you provide.
- Regression runs evaluate items with 3 threads inside one job. Very large datasets should fan out into per-item jobs.
- Prompt-injection detection is pattern based. The main defence is isolating the transcript and validating the output, not detection.

---

## Using Claude

Set `ANTHROPIC_API_KEY` in `.env`, then run `docker compose up -d` again. Configs that use `claude-opus-5-5`, `claude-sonnet-5-5` or `claude-haiku-5-5` then call the real API with schema-constrained JSON output.

Costs are estimated from list prices (`backend/app/llm/catalog.py`). One evaluation costs about $0.01–0.04 on Opus 5.5 and a fraction of a cent on Haiku 5.5.
