import { useRef, useState } from "react";
import { Details, Gate, useData } from "../components/ui";
import { API_URL, type Bulletin as B } from "../lib/data";
import { fmtDay } from "../lib/format";

const MAX = 300;
const SUGGESTED = [
  "Which forecast was best last week in the North Sea?",
  "How did the AI forecast do over the last 90 days, 2 days ahead?",
  "Was the regional forecast better in strong winds over the last 30 days?",
  "When did the last daily run finish?",
  "What does the corrected forecast say for 59.3 N, 4.5 E?",
];

interface ToolCall {
  tool: string;
  arguments: Record<string, unknown>;
  sql?: string;
  params?: string[][];
  rows?: number;
  error?: string;
}

interface AnswerBody {
  answer: string;
  tool_calls: ToolCall[];
  refused: boolean;
  failed: boolean;
}

const UNAVAILABLE = "Live questions are unavailable right now. The bulletin above is updated every day.";

export function Bulletin() {
  const b = useData<B>("demo/bulletin/latest.json");
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [ans, setAns] = useState<AnswerBody | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const awake = useRef(false);

  const wake = () => {
    if (!API_URL || awake.current) return;
    awake.current = true;
    fetch(`${API_URL}/health`).catch(() => undefined);
  };

  const ask = async (question: string) => {
    if (!question.trim()) return;
    setAns(null);
    setErr(null);
    if (!API_URL) return setErr(UNAVAILABLE);
    setBusy("Waking the question service, this can take up to a minute.");
    try {
      // Wait for the service to be awake, then give the answer 20 seconds.
      const h = await fetch(`${API_URL}/health`, { signal: AbortSignal.timeout(70000) });
      if (!h.ok) throw new Error();
      setBusy("Answering");
      const r = await fetch(`${API_URL}/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question }),
        signal: AbortSignal.timeout(22000),
      });
      const body = await r.json();
      if (r.status === 429) setErr(body.detail ?? "The daily limit for live questions is reached.");
      else if (!r.ok) setErr(UNAVAILABLE);
      else setAns(body);
    } catch {
      setErr(UNAVAILABLE);
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className="prose">
      <Gate data={b} missing="No bulletin for this day yet.">
        {(d) => (
          <article>
            <h1>Bulletin for {fmtDay(d.day)}</h1>
            {d.text.split(/\n\s*\n/).map((para, i) => (
              <p key={i}>{para}</p>
            ))}
            <p className="small">
              {d.source === "language model"
                ? "Written each day by a language model from the day's scores and run log; numbers are inserted from the data, not written by the model."
                : "Written from a fixed template today (the language model's text did not pass the checks or the service was unavailable)."}
            </p>
          </article>
        )}
      </Gate>
      <form
        className="ask"
        onSubmit={(e) => {
          e.preventDefault();
          ask(q);
        }}
      >
        <label htmlFor="q">Ask about the data</label>
        <div className="ask-row">
          <input
            id="q"
            type="text"
            maxLength={MAX}
            value={q}
            onFocus={wake}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Ask about the data, for example: Which forecast was best last week in the North Sea?"
          />
          <button type="submit" disabled={!!busy || !q.trim()}>
            Ask
          </button>
        </div>
        <span className="small">{MAX - q.length} characters left</span>
      </form>
      <ul className="suggested">
        {SUGGESTED.map((s) => (
          <li key={s}>
            <button type="button" className="link" onClick={() => (setQ(s), ask(s))}>
              {s}
            </button>
          </li>
        ))}
      </ul>
      {busy && (
        <p role="status" className="small">
          {busy}
        </p>
      )}
      {err && <p className="notice">{err}</p>}
      {ans && (
        <div className="answer" aria-live="polite">
          <p>{ans.answer}</p>
          {ans.tool_calls.length > 0 && (
            <details>
              <summary>How this was answered</summary>
              {ans.tool_calls.map((t, i) => (
                <div key={i}>
                  <p className="small">
                    {t.tool}({JSON.stringify(t.arguments)}){t.rows != null ? `: ${t.rows} rows` : ""}
                    {t.error ? `: ${t.error}` : ""}
                  </p>
                  {t.sql && (
                    <pre>
                      {t.sql}
                      {t.params ? `\n-- parameters: ${t.params.map((p) => p.join(", ")).join(" | ")}` : ""}
                    </pre>
                  )}
                </div>
              ))}
            </details>
          )}
        </div>
      )}
      <Details summary="Details">
        <p>
          The question box is a language model that can only call four read-only tools: scores over a period, the run log, the data catalogue and the
          corrected forecast at a point. It never writes SQL; each tool runs a fixed query. Questions can be up to 300 characters; answers are plain text.
          There is a limit per visitor and a daily limit for everyone.
        </p>
        <p>Questions are sent to the Groq service to be answered and are not stored by this site.</p>
        <p>Accuracy on a fixed set of 30 test questions is reported in the documentation.</p>
      </Details>
    </section>
  );
}
