from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.db import init_db
from app.routers import analytics, auth, conversations, evaluations, jobs, knowledge, orgs, playground, regression, reviews, users, versions

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="TraceScore API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (auth.router, orgs.router, users.router, conversations.router, knowledge.router, versions.router, evaluations.router, jobs.router, reviews.router, playground.router, regression.router, analytics.router):
    app.include_router(r)


@app.get("/health")
def health():
    return {"status": "ok"}
