"""The daily bulletin: plain English written by a language model, numbers by code.

1. The pipeline builds a fact list for the latest satellite day. Every number
   and every forecast or region name is a placeholder such as ``{best_name}``.
2. The language model writes 120 to 200 words that use every placeholder exactly
   once and add nothing else.
3. Code checks the text and fills the placeholders. The text is rejected if it
   has any digit or number word of its own, any forecast or region name that is
   not a placeholder, a missing or repeated placeholder, or a ranking word
   ("best", "closest", ...) in a sentence that does not name the best forecast.
4. On rejection or any service failure, the template bulletin is published.

Visitors only read the stored result; nothing is generated on request.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import date

from mfv import secrets

API_URL = "https://api.groq.com/openai/v1/chat/completions"
MODEL = "openai/gpt-oss-120b"
TIMEOUT_S = 30
MIN_WORDS, MAX_WORDS = 120, 200
SCHEMA_VERSION = 1

NAMES = {
    "aifs": "the AI forecast",
    "ifs": "the physics forecast",
    "meps": "the regional forecast",
    "corrected": "the corrected forecast",
}
REGION_NAMES = {
    "north_sea": "the North Sea",
    "norwegian_sea": "the Norwegian Sea",
    "skagerrak": "the Skagerrak",
    "coastal_waters": "the coastal waters",
}
FORBIDDEN_NAMES = (
    "aifs",
    "ifs",
    "meps",
    "ecmwf",
    "physics",
    "regional",
    "ai forecast",
    "ai model",
    "corrected",
    "north sea",
    "norwegian sea",
    "skagerrak",
    "coastal",
    "barents",
    "baltic",
    "kattegat",
)
NUMBER_WORDS = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
    "twenty",
    "thirty",
    "forty",
    "fifty",
    "sixty",
    "seventy",
    "eighty",
    "ninety",
    "hundred",
    "thousand",
    "million",
    "half",
    "quarter",
    "dozen",
    "twice",
    "thrice",
    "double",
    "triple",
    "first",
    "second",
    "third",
    "fourth",
    "fifth",
    "percent",
]
RANKING_WORDS = ("best", "closest", "most accurate", "lowest error", "smallest error", "won", "top")
PLACEHOLDER = re.compile(r"\{([a-z0-9_]+)\}")
NAME_KEYS = {"best_name", "next_name", "last_name", "corrected_name", "worst_region", "day"}
MAX_NAME_USES = 3


@dataclass
class Facts:
    day: str
    values: dict[str, str]  # placeholder -> text inserted by code
    notes: list[str]  # one line per fact, for the prompt
    best: str  # placeholder that holds the best forecast's name
    allowed_superlative: set[str] = field(default_factory=set)


def _fmt_day(d: str) -> str:
    x = date.fromisoformat(d)
    return f"{x:%a} {x.day} {x:%b %Y}"


def build_facts(day_file: dict, status: dict | None = None) -> Facts:
    h = day_file["headline"]
    fc = h["forecasts"]
    ranking = h["ranking"]
    v: dict[str, str] = {"day": _fmt_day(day_file["day"]), "n_obs": f"{h['n_obs']:,}"}
    notes = [
        "{day} is the satellite day. {n_obs} is the number of satellite measurements checked.",
    ]
    if ranking:
        v["n_forecasts"] = {1: "one", 2: "two", 3: "three"}[len(ranking)]
        notes.append("{n_forecasts} forecasts made the same day were compared.")
    if not ranking:
        v["best_name"] = "no forecast"
        notes.append("{best_name}: there were too few measurements to rank the forecasts.")
        return Facts(day_file["day"], v, notes, "best_name")
    order = ["best", "next", "last"][: len(ranking)]
    for tag, m in zip(order, ranking, strict=False):
        v[f"{tag}_name"] = NAMES[m]
        v[f"{tag}_rmse"] = f"{fc[m]['rmse']:.1f} m/s"
    notes.append(
        "Forecasts made the same day, ranked by typical error (lower is better): "
        + ", then ".join(f"{{{t}_name}} with typical error {{{t}_rmse}}" for t in order)
        + "."
    )
    share = round(100 * fc[ranking[0]]["within2"])
    v["best_within"] = f"within 2 m/s of the satellite value in {share} of 100 places"
    notes.append("{best_name} was {best_within}.")
    if "corrected" in fc and fc["corrected"].get("rmse") is not None:
        c = fc["corrected"]
        best = fc[ranking[0]]
        v["corrected_name"] = NAMES["corrected"]
        v["corrected_rmse"] = f"{c['rmse']:.1f} m/s"
        v["corrected_cmp"] = "lower" if c["rmse"] < best["rmse"] else "higher"
        notes.append(
            "{corrected_name} combines the forecasts; its typical error was {corrected_rmse}, "
            "which is {corrected_cmp} than that of {best_name}."
        )
    worst = day_file.get("worst_regions", {}).get(f"{ranking[0]}_1") or []
    if worst:
        v["worst_region"] = REGION_NAMES.get(worst[0]["region"], worst[0]["region"])
        v["worst_region_rmse"] = f"{worst[0]['rmse']:.1f} m/s"
        notes.append(
            "The largest typical error of {best_name} was in {worst_region}, at {worst_region_rmse}."
        )
    sat = [s for s in day_file["cells"]["sat_speed"] if s is not None]
    if sat:
        v["max_wind"] = f"{max(sat):.0f} m/s"
        notes.append("The strongest wind the satellites measured (cell average) was {max_wind}.")
    if status is not None:
        stale = [s["label"] for s in status.get("sources", []) if s.get("status") != "fresh"]
        v["freshness"] = (
            "all sources delivered on time" if not stale else "late data from " + ", ".join(stale)
        )
        notes.append("Pipeline status: {freshness}.")
    if h.get("few_obs"):
        notes.append(
            "There were few measurements on this day; say the result should be read with care."
        )
    return Facts(day_file["day"], v, notes, "best_name")


def prompt(f: Facts) -> list[dict]:
    keys = ", ".join("{" + k + "}" for k in f.values)
    system = (
        "You write a short daily bulletin about how well wind forecasts at sea matched satellite "
        "measurements. Write plain English for a general reader, 140 to 180 words, in two "
        "paragraphs, no headings, no lists, no markdown. Use every placeholder below exactly once, "
        "written with its curly braces, and add no facts of your own. Never write digits or "
        "number words (such as one, two, first, second, third, half, percent): every number "
        "comes from a placeholder. Never write the name of any forecast, model, organization "
        "or sea area: those only come from placeholders. Use words like best or closest only in the "
        "sentence that contains {best_name}. Every sentence must restate one or more of the facts: "
        "do not interpret, explain, speculate or add context. Write the numbers only through "
        "placeholders, for example {n_forecasts} forecasts, never the word itself."
    )
    user = (
        "Placeholders: "
        + keys
        + "\n\nFacts:\n- "
        + "\n- ".join(f.notes)
        + "\n\nLength: 140 to 180 words."
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def check(text: str, f: Facts) -> list[str]:
    """Reasons to reject the model's text (empty list means accepted)."""
    problems = []
    used = PLACEHOLDER.findall(text)
    for k in f.values:
        n = used.count(k)
        # Numbers appear exactly once; a name may be repeated (it adds no fact).
        if not (1 <= n <= MAX_NAME_USES if k in NAME_KEYS else n == 1):
            problems.append(f"placeholder {{{k}}} used {n} times")
    for k in set(used) - set(f.values):
        problems.append(f"unknown placeholder {{{k}}}")
    bare = PLACEHOLDER.sub(" ", text)
    if re.search(r"\d", bare):
        problems.append("digit outside placeholders")
    low = bare.lower()
    for w in NUMBER_WORDS:
        if re.search(rf"\b{w}\b", low):
            problems.append(f"number word '{w}'")
    for name in FORBIDDEN_NAMES:
        if re.search(rf"\b{re.escape(name)}\b", low):
            problems.append(f"name '{name}' outside placeholders")
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        s = sentence.lower()
        if (
            any(re.search(rf"\b{w}\b", s) for w in RANKING_WORDS)
            and "{" + f.best + "}" not in sentence
        ):
            problems.append("ranking word in a sentence without the best forecast")
            break
    words = len(re.findall(r"[A-Za-z0-9.,/]+", fill(text, f) if not problems else bare))
    if not MIN_WORDS <= words <= MAX_WORDS:
        problems.append(f"{words} words")
    if re.search(r"[#*_`\[\]<>]", bare):
        problems.append("markup")
    if any(c in text for c in DASHES):
        problems.append("dash character")
    return problems


# En dash, em dash; curly quotes become straight ones.
DASHES = (chr(0x2013), chr(0x2014))
QUOTES = str.maketrans({chr(0x2018): "'", chr(0x2019): "'", chr(0x201C): '"', chr(0x201D): '"'})


def fill(text: str, f: Facts) -> str:
    out = PLACEHOLDER.sub(lambda m: f.values[m.group(1)], text).translate(QUOTES)
    out = re.sub(r"[ \t]+\n", "\n", out).strip()
    return re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), out)


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def template(f: Facts) -> str:
    v = f.values
    parts = [f"On {v['day']}, {v['n_obs']} satellite measurements of wind at sea were checked."]
    if "best_rmse" in v:
        parts.append(
            f"{_cap(v['best_name'])} was closest to the satellites, with a typical error of "
            f"{v['best_rmse']}, and was {v['best_within']}."
        )
        for t in ("next", "last"):
            if f"{t}_name" in v:
                parts.append(f"{_cap(v[t + '_name'])} had a typical error of {v[t + '_rmse']}.")
    else:
        parts.append("There were too few measurements to rank the forecasts.")
    if "corrected_rmse" in v:
        parts.append(
            f"The corrected forecast had a typical error of {v['corrected_rmse']}, "
            f"{v['corrected_cmp']} than the best raw forecast."
        )
    if "worst_region" in v:
        parts.append(
            f"The largest typical error of the best forecast was in {v['worst_region']} "
            f"({v['worst_region_rmse']})."
        )
    if "max_wind" in v:
        parts.append(f"The strongest wind measured was {v['max_wind']}.")
    if "freshness" in v:
        parts.append(f"Pipeline status: {v['freshness']}.")
    return " ".join(parts)


class RateLimitedError(RuntimeError):
    def __init__(self, wait: float) -> None:
        super().__init__(f"rate limited, retry after {wait} s")
        self.wait = wait


MAX_WAIT_S = 65


def call_llm(messages: list[dict], key: str, timeout: float = TIMEOUT_S) -> tuple[str, dict]:
    import httpx

    r = httpx.post(
        API_URL,
        headers={"Authorization": f"Bearer {key}"},
        json={
            "model": MODEL,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": 1500,
            "reasoning_effort": "low",
        },
        timeout=timeout,
    )
    if r.status_code == 429:
        raise RateLimitedError(float(r.headers.get("retry-after", "10")))
    r.raise_for_status()
    body = r.json()
    limits = {k: v for k, v in r.headers.items() if k.lower().startswith("x-ratelimit")}
    return body["choices"][0]["message"]["content"].strip(), limits


def generate(day_file: dict, status: dict | None = None, attempts: int = 3) -> dict:
    f = build_facts(day_file, status)
    key = secrets.get("LLM_API_KEY")
    rec = {"schema_version": SCHEMA_VERSION, "day": f.day, "model": MODEL, "attempts": []}
    if key:
        for _ in range(attempts):
            t0 = time.time()
            try:
                text, _limits = call_llm(prompt(f), key)
                problems = check(text, f)
            except RateLimitedError as exc:
                rec["attempts"].append({"ok": False, "error": "rate limited"})
                if exc.wait > MAX_WAIT_S:
                    break
                time.sleep(exc.wait)
                continue
            except Exception as exc:  # service failure: template
                rec["attempts"].append(
                    {
                        "ok": False,
                        "error": type(exc).__name__,
                        "seconds": round(time.time() - t0, 1),
                    }
                )
                continue
            rec["attempts"].append(
                {
                    "ok": not problems,
                    "problems": problems[:5],
                    "seconds": round(time.time() - t0, 1),
                }
            )
            if not problems:
                rec |= {"text": fill(text, f), "source": "language model"}
                return rec
    rec |= {"text": template(f), "source": "template"}
    return rec


def to_json(rec: dict) -> str:
    return json.dumps(rec, separators=(",", ":"))
