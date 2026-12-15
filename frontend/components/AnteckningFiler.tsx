"use client";

/** Filerna i anteckningsblocket: vitlistan och taket som kontrolleras innan uppladdning,
 *  och listan där en fil laddas ned eller tas bort. */

import { useState } from "react";
import { Download, Trash2, X } from "lucide-react";
import type { AnteckningFil, Filregler } from "@/lib/api";

export function storlekText(bytes: number): string {
  if (bytes < 1_000) return `${bytes} B`;
  if (bytes < 1_000_000) return `${Math.round(bytes / 1_000)} kB`;
  return `${(bytes / 1_000_000).toFixed(1).replace(".", ",")} MB`;
}

/** Felmeddelande för filer som inte går att ta emot, eller "" om alla går. */
export function filfel(filer: File[], regler: Filregler): string {
  for (const f of filer) {
    const andelse = f.name.includes(".") ? f.name.split(".").pop()!.toLowerCase() : "";
    if (!regler.filandelser.includes(andelse)) {
      return `${f.name}: filtypen stöds inte. Ladda upp PDF, Office- eller OpenDocument-filer, text, CSV eller bilder.`;
    }
    if (f.size > regler.max_bytes) return `${f.name} är för stor (max ${storlekText(regler.max_bytes)}).`;
    if (f.size === 0) return `${f.name} är tom.`;
  }
  return "";
}

const pillKnapp =
  "inline-flex shrink-0 items-center gap-4 rounded-full border border-hairline px-10 py-3 text-[12px] font-semibold text-dark-secondary transition hover:border-dark-primary hover:text-dark-primary focus-visible:outline-solid focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring";

const fokus =
  "focus-visible:outline-solid focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring";

/** Bifogade filer: namnet laddar ned, krysset tar bort (efter bekräftelse). */
export function FilLista({
  filer,
  onDelete,
}: {
  filer: AnteckningFil[];
  onDelete: (filId: number) => Promise<void>;
}) {
  const [bekrafta, setBekrafta] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [fel, setFel] = useState("");

  async function taBort(id: number) {
    setBusy(true);
    setFel("");
    try {
      await onDelete(id);
      setBekrafta(null);
    } catch {
      setFel("Kunde inte ta bort filen. Försök igen.");
    } finally {
      setBusy(false);
    }
  }

  if (filer.length === 0) return null;
  return (
    <>
      <ul className="mt-12 flex flex-col gap-6" aria-label="Bifogade filer">
        {filer.map((f) => (
          <li
            key={f.id}
            className="flex flex-wrap items-center gap-8 rounded-10 border border-hairline bg-background-200 px-12 py-8"
          >
            <Download size={14} className="shrink-0 text-dark-secondary" aria-hidden="true" />
            <a
              href={`/api/filer/${f.id}`}
              download={f.filnamn}
              className={`min-w-0 flex-1 truncate rounded-xs text-small font-semibold text-vattjom-text-primary underline-offset-2 hover:underline ${fokus}`}
            >
              {f.filnamn}
            </a>
            <span className="shrink-0 text-small tabular-nums text-dark-secondary">
              {storlekText(f.storlek)}
            </span>
            {bekrafta === f.id ? (
              <span className="flex shrink-0 items-center gap-6">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => taBort(f.id)}
                  className={`${pillKnapp} border-error-text text-error-text hover:border-error-text hover:text-error-text`}
                >
                  <Trash2 size={13} aria-hidden="true" />
                  Ta bort filen
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setBekrafta(null)}
                  className={pillKnapp}
                >
                  Avbryt
                </button>
              </span>
            ) : (
              <button
                type="button"
                aria-label={`Ta bort ${f.filnamn}`}
                onClick={() => {
                  setFel("");
                  setBekrafta(f.id);
                }}
                className={`grid h-28 w-28 shrink-0 place-items-center rounded-full text-dark-secondary transition hover:bg-background-content hover:text-dark-primary ${fokus}`}
              >
                <X size={14} aria-hidden="true" />
              </button>
            )}
          </li>
        ))}
      </ul>
      {fel && (
        <p role="alert" className="mt-8 text-small text-error-text">
          {fel}
        </p>
      )}
    </>
  );
}
