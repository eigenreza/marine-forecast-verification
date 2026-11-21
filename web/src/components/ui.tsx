import { Component, type ReactNode, useEffect, useId, useState } from "react";
import { DataError, load } from "../lib/data";
import { fmtDay } from "../lib/format";

// ---------------------------------------------------------------- data hook

export type Loaded<T> = { state: "loading" } | { state: "ready"; data: T } | { state: "missing" } | { state: "error"; message: string };

export function useData<T>(path: string | null): Loaded<T> {
  const [s, setS] = useState<Loaded<T>>({ state: "loading" });
  useEffect(() => {
    if (!path) return;
    let live = true;
    setS({ state: "loading" });
    load<T>(path)
      .then((data) => live && setS({ state: "ready", data }))
      .catch((e: unknown) => {
        if (!live) return;
        if (e instanceof DataError && e.message === "missing") setS({ state: "missing" });
        else setS({ state: "error", message: e instanceof Error ? e.message : "The data could not be read." });
      });
    return () => {
      live = false;
    };
  }, [path]);
  return s;
}

// ---------------------------------------------------------------- states

export function Loading() {
  return (
    <div className="loading" role="status" aria-live="polite">
      <div className="progress" />
      Loading
    </div>
  );
}

export function Notice({ children }: { children: ReactNode }) {
  return <p className="notice">{children}</p>;
}

export function Gate<T>({ data, missing, children }: { data: Loaded<T>; missing: string; children: (d: T) => ReactNode }) {
  if (data.state === "loading") return <Loading />;
  if (data.state === "missing") return <Notice>{missing}</Notice>;
  if (data.state === "error") return <Notice>{data.message}</Notice>;
  return <>{children(data.data)}</>;
}

// ---------------------------------------------------------------- controls

export interface Choice<K extends string> {
  key: K;
  label: string;
  disabled?: string; // reason, shown on hover, focus and tap
}

export function Segmented<K extends string>({ label, value, choices, onChange }: { label: string; value: K; choices: Choice<K>[]; onChange: (k: K) => void }) {
  const [reason, setReason] = useState<string | null>(null);
  const id = useId();
  return (
    <div className="segmented-wrap">
      <span className="control-label" id={id}>
        {label}
      </span>
      <div className="segmented" role="radiogroup" aria-labelledby={id}>
        {choices.map((c) => (
          <button
            key={c.key}
            type="button"
            role="radio"
            aria-checked={value === c.key}
            aria-disabled={c.disabled ? true : undefined}
            className={value === c.key ? "on" : ""}
            title={c.disabled}
            onClick={() => (c.disabled ? setReason(c.disabled) : onChange(c.key))}
            onFocus={() => c.disabled && setReason(c.disabled)}
            onBlur={() => setReason(null)}
            onMouseLeave={() => setReason(null)}
            onKeyDown={(e) => {
              const i = choices.findIndex((x) => x.key === value);
              const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
              if (!step) return;
              e.preventDefault();
              for (let j = 1; j <= choices.length; j++) {
                const n = choices[(i + step * j + choices.length) % choices.length];
                if (!n.disabled) return onChange(n.key);
              }
            }}
          >
            {c.label}
          </button>
        ))}
      </div>
      {reason && (
        <span className="reason" role="note">
          {reason}
        </span>
      )}
    </div>
  );
}

export function DateStepper({ value, days, provisional, onChange }: { value: string; days: string[]; provisional: string[]; onChange: (d: string) => void }) {
  const i = days.indexOf(value);
  const prev = i > 0 ? days[i - 1] : null;
  const next = i >= 0 && i < days.length - 1 ? days[i + 1] : null;
  return (
    <div
      className="stepper"
      role="group"
      aria-label="Satellite day"
      onKeyDown={(e) => {
        if (e.key === "ArrowLeft" && prev) onChange(prev);
        if (e.key === "ArrowRight" && next) onChange(next);
      }}
    >
      <button type="button" disabled={!prev} onClick={() => prev && onChange(prev)} aria-label="Previous day">
        ‹
      </button>
      <span className="stepper-date" aria-live="polite">
        {fmtDay(value)}
        {provisional.includes(value) && <span className="provisional"> provisional</span>}
      </span>
      <button type="button" disabled={!next} onClick={() => next && onChange(next)} aria-label="Next day">
        ›
      </button>
    </div>
  );
}

export function Details({ summary, children }: { summary: string; children: ReactNode }) {
  return (
    <details className="details">
      <summary>{summary}</summary>
      <div className="details-body">{children}</div>
    </details>
  );
}

export function Intro({ what, how }: { what: string; how?: string }) {
  return (
    <div className="intro">
      <p>{what}</p>
      {how && <p className="how">{how}</p>}
    </div>
  );
}

export function TooFew() {
  return <span className="too-few">Too few to tell</span>;
}

// ---------------------------------------------------------------- error boundary

export class PageBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (this.state.failed) return <Notice>This page could not be shown. The other tabs still work.</Notice>;
    return this.props.children;
  }
}
