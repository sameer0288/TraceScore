# Architecture

## System overview

```mermaid
flowchart LR
    subgraph Browser
        UI[React + TypeScript SPA]
    end

    subgraph API["FastAPI (stateless)"]
        AUTH[JWT auth + role permissions<br/>org context on every request]
        ING[Conversation ingestion<br/>JSON / CSV / TXT parsers]
        KBAPI[Knowledge base<br/>extract · chunk · embed]
        CFG[Versioned criteria, prompts<br/>and model configs]
        REV[Human review]
        PG[Playground]
        REG[Datasets · regression · gate]
        ANA[Dashboard · analytics · observability]
    end

    subgraph Worker["Worker pool (python -m app.worker)"]
        Q[Job claimer<br/>FOR UPDATE SKIP LOCKED]
        PIPE[Evaluation pipeline]
        RR[Regression runner]
        HB[Heartbeat + stale-job recovery<br/>+ scheduled regressions]
    end

    subgraph Postgres["PostgreSQL 16 + pgvector"]
        T[(tenant tables<br/>org_id everywhere)]
        V[(kb_chunks<br/>vector HNSW + tsvector GIN)]
        J[(jobs queue)]
    end

    LLM[[Claude API<br/>or offline mock models]]
    EMB[[fastembed<br/>bge-small, local]]

    UI -->|REST + bearer token| AUTH
    AUTH --> ING & KBAPI & CFG & REV & PG & REG & ANA
    ING --> T
    KBAPI --> EMB --> V
    PG & REG & ING -->|enqueue| J
    J --> Q --> PIPE & RR
    RR --> PIPE
    PIPE -->|hybrid search, org-filtered| V
    PIPE -->|structured JSON| LLM
    PIPE --> T
    REV --> T
    ANA --> T
```

## Evaluation pipeline

```mermaid
flowchart TD
    A[load conversation, prompt version,<br/>criteria version, model config] --> B[guard: detect injection patterns,<br/>wrap transcript in tags, strip closing tags]
    B --> C[retrieve: one hybrid search per agent claim<br/>org-scoped, active docs only, similarity threshold]
    C --> D[prompt: render versioned template<br/>criteria + D1..Dn evidence + transcript]
    D --> E{LLM call}
    E -->|timeout / 429 / 5xx| E2[retry with backoff + jitter<br/>honour retry-after]
    E2 --> E
    E -->|retries exhausted| F[fallback model if configured]
    F --> E
    E -->|non-retriable| X[fail fast, record error code]
    E --> G[parse: Pydantic schema check]
    G -->|invalid| H[one repair round with the exact error]
    H --> G
    G --> I[validate against sources:<br/>quotes exist · citations are real · uncited verdicts downgraded]
    I --> J[deterministic score:<br/>weights · mandatory criteria · violations]
    J --> K[persist scores, findings, trace,<br/>tokens, cost, latency · route to review]
```

Every box above is a timed stage in `evaluation.trace`, visible on the Observability tab of an evaluation.

## Human review and regression

```mermaid
flowchart LR
    P[Production evaluation] -->|fails, violation, injection,<br/>weak evidence or sampled| RQ[Review queue]
    RQ --> R[Reviewer corrects scores,<br/>approves / rejects findings]
    R --> H[(human_score, human_decision,<br/>human_overall — AI result untouched)]
    H --> M[AI accuracy metrics<br/>agreement · MAE · flag precision]
    H -->|add as reference item| DS[(Reference dataset)]
    DS --> RUN[Regression run:<br/>candidate vs production]
    RUN --> MET[recall · precision · accuracy · MAE<br/>human agreement · cost · latency]
    MET --> GATE{Quality gate}
    GATE -->|pass| PROMO[Promotion allowed /<br/>auto-promote]
    GATE -->|fail| BLOCK[Promotion blocked + alert]
```

## Multi-tenancy

- Every tenant table has `org_id`. Requests resolve an org context from the JWT user (members) or the `X-Org-Id` header (super admins only, validated).
- All reads go through scoped queries (`get_owned`, `scoped_conversations`, `scoped_evaluations`). A record from another org answers **404**, not 403, so ids cannot be probed.
- Retrieval filters chunks by `org_id` and `status = active` inside the SQL query itself, so no prompt can reach another tenant's documents: they are never in the model's context.
- Support agents are further restricted to conversations assigned to them.

## Data model (main tables)

| Table | Purpose |
|---|---|
| organizations, users | tenants, roles |
| conversations, messages | transcripts with speaker, timestamp, channel, agent |
| kb_documents, kb_chunks | policies and their embedded chunks (`vector(384)`, generated `tsvector`) |
| criteria_versions, prompt_versions | immutable once published |
| eval_configs | provider + model + prompt version + criteria version; one `production` per org |
| evaluations | one execution: ids of everything used, AI output, trace, tokens, cost, latency, human verdict |
| evaluation_scores, findings | per-criterion scores and per-claim findings, each with AI and human columns |
| reviews | review history with diffs |
| jobs | background queue with idempotency key, attempts, heartbeat |
| datasets, dataset_items | reference data with expected results |
| regression_runs, alerts | metrics, gate verdict, promotion, quality alerts |
