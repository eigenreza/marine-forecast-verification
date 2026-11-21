"""HTTP API: scores, corrected forecast at a point, catalogue search, questions.

Runs on a small free plan (60 CPU minutes a day, 1 GB memory, no always-on), so:
- every answer comes from local copies of the published tables, refreshed in
  the background every 30 minutes, never fetched per request;
- repeated requests are answered from an in-memory cache keyed by data version;
- per-visitor rate limits (IP addresses are hashed with a random per-process
  salt and kept in memory only) and a global daily cap on questions, set well
  below the language-model service's free limits.

Question text is never stored; the log keeps counts, tool names, latency and
success only.
"""

from __future__ import annotations

import hashlib
import logging
import os
import secrets as pysecrets
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from mfv.api import agent, queries
from mfv.api.data import REFRESH_S, Store, base_url

log = logging.getLogger("mfv.api")
QUESTIONS_PER_HOUR = 10  # per visitor
REQUESTS_PER_MINUTE = 120  # per visitor, other endpoints
DAILY_QUESTION_CAP = 15  # all visitors; about 4K tokens each against 200K tokens a day
SALT = pysecrets.token_bytes(16)
ALLOWED_ORIGINS = os.environ.get(
    "MFV_ALLOWED_ORIGINS", "https://eigenreza.github.io,http://localhost:5173"
).split(",")


@dataclass
class Context:
    store: Store
    engine: queries.Engine | None = None
    base: str = ""

    @property
    def root(self) -> Path:
        return self.store.root

    def version(self) -> str:
        return hashlib.sha256(str(self.store.manifest.get("total_bytes", 0)).encode()).hexdigest()[
            :12
        ]


class Limiter:
    def __init__(self) -> None:
        self.hits: dict[tuple[str, str], deque] = defaultdict(deque)
        self.day = datetime.now(UTC).date()
        self.questions_today = 0
        self.lock = threading.Lock()

    @staticmethod
    def visitor(request: Request) -> str:
        ip = request.headers.get("x-forwarded-for", request.client.host if request.client else "")
        return hashlib.sha256(SALT + ip.split(",")[0].strip().encode()).hexdigest()[:16]

    def allow(self, key: str, kind: str, limit: int, window_s: float) -> bool:
        now = time.time()
        with self.lock:
            q = self.hits[(key, kind)]
            while q and q[0] < now - window_s:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def take_question(self) -> bool:
        with self.lock:
            today = datetime.now(UTC).date()
            if today != self.day:
                self.day, self.questions_today = today, 0
            if self.questions_today >= DAILY_QUESTION_CAP:
                return False
            self.questions_today += 1
            return True


CTX = Context(store=Store(), base=base_url())
LIMITER = Limiter()
CACHE: dict[tuple, tuple[str, object]] = {}
STATS = {"questions": 0, "answered": 0, "refused": 0, "failed": 0, "seconds": 0.0, "tools": {}}


def load(source: str | None = None) -> dict:
    res = CTX.store.refresh(source)
    scores = CTX.root / "data" / "scores" / "daily_stats.parquet"
    if res.get("ok") and scores.exists():
        CTX.engine = queries.Engine(CTX.root)
        CACHE.clear()
    return res


def _refresher(stop: threading.Event) -> None:
    while not stop.wait(REFRESH_S):
        try:
            load()
        except Exception as exc:  # keep serving the previous copy
            log.warning("refresh failed: %s", type(exc).__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    stop = threading.Event()
    threading.Thread(target=lambda: _safe_load(), daemon=True).start()
    threading.Thread(target=_refresher, args=(stop,), daemon=True).start()
    yield
    stop.set()


def _safe_load() -> None:
    try:
        load(os.environ.get("MFV_DATA_SOURCE"))
    except Exception as exc:
        log.warning("initial load failed: %s", type(exc).__name__)


app = FastAPI(
    title="Marine forecast verification API",
    version="1",
    description="Scores of AI, physics, regional and corrected wind forecasts at sea off Norway "
    "against satellite winds, the corrected forecast at a point, catalogue search and a "
    "question box. Data refreshed from the published tables every 30 minutes.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


def _limit(request: Request, kind: str = "get") -> None:
    if not LIMITER.allow(LIMITER.visitor(request), kind, REQUESTS_PER_MINUTE, 60):
        raise HTTPException(429, "Too many requests; please wait a minute.")


def _engine() -> queries.Engine:
    if CTX.engine is None:
        raise HTTPException(503, "The service is still loading its data; try again shortly.")
    return CTX.engine


def _cached(key: tuple, fn):
    v = CTX.version()
    hit = CACHE.get(key)
    if hit and hit[0] == v:
        return hit[1]
    out = fn()
    if len(CACHE) > 500:
        CACHE.clear()
    CACHE[key] = (v, out)
    return out


@app.get("/health")
def health() -> dict:
    """Liveness and data freshness."""
    e = CTX.engine
    return {
        "status": "ok" if e else "loading",
        "latest_satellite_day": e.latest_day.isoformat() if e else None,
        "data_loaded_at": datetime.fromtimestamp(CTX.store.loaded_at, UTC).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        if CTX.store.loaded_at
        else None,
        "questions_left_today": max(0, DAILY_QUESTION_CAP - LIMITER.questions_today),
    }


@app.get("/scores")
def scores(
    request: Request,
    lead_day: int = Query(1, ge=1, le=3),
    region: str = Query("all", description="all, north_sea, norwegian_sea, skagerrak, coastal"),
    wind_class: str = Query("all", description="all or 0 to 4 (satellite speed classes)"),
    window: str = Query("last_30_days", description="last_7_days, last_30_days, last_90_days, all"),
    start: str | None = Query(None, description="YYYY-MM-DD (overrides window)"),
    end: str | None = Query(None, description="YYYY-MM-DD"),
) -> dict:
    """Pooled scores of every forecast, with the SQL that produced them."""
    _limit(request)
    e = _engine()
    try:
        res = _cached(
            ("scores", lead_day, region, wind_class, window, start, end),
            lambda: e.scores(lead_day, region, wind_class, window, start, end),
        )
    except queries.QueryError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"rows": res.rows, "sql": res.sql, "params": [[str(x) for x in p] for p in res.params]}


@app.get("/forecast")
def forecast(
    request: Request, lat: float = Query(..., ge=56, le=71), lon: float = Query(..., ge=0, le=20)
) -> dict:
    """Corrected wind speed for the next 3 days at the nearest sea cell: median and ranges."""
    _limit(request)
    nc = CTX.store.latest_corrected()
    if nc is None:
        raise HTTPException(503, "No corrected forecast is available yet.")
    try:
        return _cached(
            ("forecast", round(lat, 2), round(lon, 2)), lambda: queries.forecast_at(nc, lat, lon)
        )
    except queries.QueryError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/catalog/search")
def catalog_search(
    request: Request,
    collection: str | None = None,
    start: str | None = Query(None, description="YYYY-MM-DD"),
    end: str | None = Query(None, description="YYYY-MM-DD"),
    limit: int = Query(20, ge=1, le=100),
) -> dict:
    """Search the STAC catalogue of published products."""
    _limit(request)
    items = _cached(
        ("stac", collection, start, end, limit),
        lambda: queries.search_catalog(CTX.root, CTX.base, collection, start, end, limit),
    )
    return {"items": items}


class Question(BaseModel):
    question: str = Field(..., max_length=agent.MAX_QUESTION)


@app.post("/ask")
def ask(request: Request, q: Question) -> dict:
    """Answer a question about the data with read-only tools; shows the tools and SQL used."""
    if not LIMITER.allow(LIMITER.visitor(request), "ask", QUESTIONS_PER_HOUR, 3600):
        raise HTTPException(429, "You have asked many questions this hour; please try later.")
    e = _engine()
    norm = " ".join(q.question.lower().split())
    hit = CACHE.get(("ask", norm))
    if hit and hit[0] == CTX.version():
        return hit[1]
    if not LIMITER.take_question():
        raise HTTPException(
            429, "The daily limit for live questions is reached; it resets at midnight UTC."
        )
    from mfv import secrets

    key = secrets.get("LLM_API_KEY")
    if not key:
        raise HTTPException(503, "Live questions are unavailable right now.")
    ctx = type("Ctx", (), {"engine": e, "root": CTX.root, "base": CTX.base, "store": CTX.store})()
    ans = agent.ask(q.question, agent.groq_chat(key), ctx)
    STATS["questions"] += 1
    STATS["refused" if ans.refused else "failed" if ans.failed else "answered"] += 1
    STATS["seconds"] += ans.seconds
    for c in ans.tool_calls:
        STATS["tools"][c["tool"]] = STATS["tools"].get(c["tool"], 0) + 1
    out = {
        "answer": ans.answer,
        "tool_calls": ans.tool_calls,
        "refused": ans.refused,
        "failed": ans.failed,
        "seconds": ans.seconds,
    }
    if not ans.failed:
        CACHE[("ask", norm)] = (CTX.version(), out)
    return out


@app.get("/stats")
def stats() -> dict:
    """Counts only: questions, outcomes, tool use and total seconds (no question text)."""
    return STATS
