import * as Plot from "@observablehq/plot";
import { useEffect, useRef, useState } from "react";

// Renders an Observable Plot chart at the width of its column (unless the
// options fix one); the label is its one-sentence summary for screen readers.
export function PlotFigure({ options, label }: { options: Plot.PlotOptions; label: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.floor(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    if (!ref.current || !width) return;
    let chart: SVGSVGElement | HTMLElement;
    try {
      chart = Plot.plot({
        style: { fontFamily: "Inter, system-ui, sans-serif", fontSize: "12px", background: "transparent", color: "#1C1C1A" },
        ...options,
        width: Math.min(options.width ?? width, width),
      });
    } catch {
      // A chart that cannot be drawn says so; the rest of the page stays.
      chart = document.createElement("p");
      chart.className = "notice";
      chart.textContent = "This chart could not be drawn.";
    }
    chart.setAttribute("aria-hidden", "true");
    ref.current.replaceChildren(chart);
    return () => chart.remove();
  }, [options, width]);

  return (
    <figure className="plot">
      <div ref={ref} />
      <figcaption className="sr-only">{label}</figcaption>
    </figure>
  );
}
