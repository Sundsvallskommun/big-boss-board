"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { ChevronRight, NotebookText } from "lucide-react";

const fokus =
  "focus-visible:outline-solid focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring";

/** Icke-modal panel så att det går att byta kort med anteckningarna öppna. */
export function SidoPanel({
  oppen,
  onOppna,
  onStang,
  kortNamn,
  harInnehall,
  children,
}: {
  oppen: boolean;
  onOppna: () => void;
  onStang: () => void;
  kortNamn: string;
  harInnehall: boolean;
  children: ReactNode;
}) {
  const flik = useRef<HTMLButtonElement>(null);
  const rubrikRef = useRef<HTMLHeadingElement>(null);
  const varOppen = useRef(oppen);

  // Fokus följer panelen: in till rubriken när den öppnas, tillbaka till fliken när den
  // stängs — men bara vid en faktisk växling, inte vid första renderingen.
  useEffect(() => {
    if (oppen === varOppen.current) return;
    varOppen.current = oppen;
    const mal = oppen ? rubrikRef.current : flik.current;
    requestAnimationFrame(() => mal?.focus());
  }, [oppen]);

  useEffect(() => {
    if (!oppen) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onStang();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [oppen, onStang]);

  return (
    <>
      <button
        ref={flik}
        type="button"
        onClick={onOppna}
        aria-expanded={oppen}
        aria-controls="anteckningsblock-panel"
        aria-label={`Visa anteckningsblock för ${kortNamn}${harInnehall ? " (har innehåll)" : ""}`}
        title="Anteckningsblock"
        tabIndex={oppen ? -1 : 0}
        className={`fixed top-1/2 right-0 z-40 flex -translate-y-1/2 flex-col items-center gap-6 rounded-l-12 bg-vattjom-surface-primary px-6 py-14 text-white md:px-10 shadow-lg transition hover:bg-vattjom-text-primary motion-reduce:transition-none ${fokus} ${
          oppen ? "pointer-events-none translate-x-full opacity-0" : ""
        }`}
      >
        <NotebookText size={20} strokeWidth={2.2} aria-hidden="true" />
        {harInnehall && (
          <span aria-hidden="true" className="h-8 w-8 rounded-full bg-background-content" />
        )}
      </button>

      <aside
        id="anteckningsblock-panel"
        aria-labelledby="anteckningsblock-rubrik"
        inert={!oppen}
        className={`fixed inset-y-0 right-0 z-50 flex w-full max-w-[560px] flex-col border-l border-hairline bg-background-content shadow-xl transition-transform duration-200 motion-reduce:transition-none ${
          oppen ? "translate-x-0" : "translate-x-full"
        }`}
      >
        <div className="flex items-center gap-12 border-b border-hairline px-20 py-16">
          <button
            type="button"
            onClick={onStang}
            aria-label="Minimera anteckningsblock"
            title="Minimera"
            className={`grid h-36 w-36 shrink-0 place-items-center rounded-full border border-hairline text-dark-secondary transition hover:border-dark-primary hover:text-dark-primary ${fokus}`}
          >
            <ChevronRight size={18} strokeWidth={2.2} aria-hidden="true" />
          </button>
          <div className="min-w-0">
            <h2
              id="anteckningsblock-rubrik"
              ref={rubrikRef}
              tabIndex={-1}
              className="font-header text-base font-bold leading-tight tracking-tight outline-hidden"
            >
              Anteckningsblock
            </h2>
            <div className="eyebrow-sm mt-2 truncate text-dark-secondary">{kortNamn}</div>
          </div>
          <span className="ml-auto grid h-34 w-34 shrink-0 place-items-center rounded-10 bg-vattjom-background-100 text-vattjom-text-primary">
            <NotebookText size={18} strokeWidth={2} aria-hidden="true" />
          </span>
        </div>
        {children}
      </aside>
    </>
  );
}
