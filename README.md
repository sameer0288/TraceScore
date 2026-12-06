# TraceScore

**AI quality assurance and compliance for customer support conversations.**

TraceScore reads phone, email and chat transcripts and scores every agent against configurable criteria. It checks each claim the agent made against the company's own policy documents, then lets supervisors review the AI's decisions and measure how reliable the AI is.

Every score can be traced back to:
- the transcript quote it came from,
- the policy section that supports or contradicts it,
- the prompt version, criteria version and model that produced it.

> Built for the Rockfort IT Infosoft Round 1 assignment. All companies, people, policies and conversations are synthetic.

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

## The engineering scenario: a cheaper model that gets compliance wrong

> An organization introduces a new AI model that reduces costs but marks several violating conversations as compliant.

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
- **Audio transcription.** Phone calls are imported as transcripts, as the brief describes.
- **Streaming responses and the Message Batches API.** Evaluations already run in the background, so per-request latency matters less than reliability.
- **SSO, password reset, refresh tokens.** Standard work, out of scope for the assignment.

**Known limitations**

- The mock models are rule-based stand-ins. They show how the system behaves, not how well a real LLM judges quality. Claude results depend on the API key you provide.
- Regression runs evaluate items with 3 threads inside one job. Very large datasets should fan out into per-item jobs.
- Prompt-injection detection is pattern based. The main defence is isolating the transcript and validating the output, not detection.

---

## Using Claude

Set `ANTHROPIC_API_KEY` in `.env`, then run `docker compose up -d` again. Configs that use `claude-opus-5-5`, `claude-sonnet-5-5` or `claude-haiku-5-5` then call the real API with schema-constrained JSON output.

Costs are estimated from list prices (`backend/app/llm/catalog.py`). One evaluation costs about $0.01–0.04 on Opus 5.5 and a fraction of a cent on Haiku 5.5.
