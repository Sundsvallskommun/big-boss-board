"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Button, FormLabel, Textarea } from "@/components/ui";
import { type Anteckningsblock, sparaAnteckningsblock } from "@/lib/api";
import { SidoPanel } from "./SidoPanel";

const MANADER = ["jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "okt", "nov", "dec"];

/** Väntetid efter senaste tangenttryckningen innan blocket sparas. */
const SPARA_EFTER_MS = 1200;
type Lage = "sparat" | "osparat" | "sparar" | "fel";

/** ISO-datum → "14 okt 2026", ur strängen och utan locale (ingen hydrerings-krock). */
function datum(iso: string | null): string {
  const m = iso ? /^(\d{4})-(\d{2})-(\d{2})/.exec(iso) : null;
  return m ? `${Number(m[3])} ${MANADER[Number(m[2]) - 1]} ${m[1]}` : "";
}

function klockslag(d: Date): string {
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

/** Varje kort äger sitt utkast även när ett annat kort visas. */
export function AnteckningsblockDock({
  aktiv,
  oppen,
  onOppna,
  onStang,
  organisationId,
  areaId,
  kortNamn,
  block,
}: {
  aktiv: boolean;
  oppen: boolean;
  onOppna: () => void;
  onStang: () => void;
  organisationId: number;
  areaId: number;
  kortNamn: string;
  block?: Anteckningsblock;
}) {
  const [text, setText] = useState(block?.text ?? "");
  const [lage, setLage] = useState<Lage>("sparat");
  // Klockslaget visas bara för sparningar i den här sessionen — serverns lokaltid är en
  // annan än webbläsarens, så ett klockslag i första renderingen hade krockat vid hydrering.
  const [sparadKl, setSparadKl] = useState<string | null>(null);
  const sparad = useRef(block?.text ?? "");
  const aktuell = useRef(text);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const sparar = useRef(false);

  // Högst ett anrop åt gången per kort. Om texten ändras medan anropet
  // pågår skickas bara det senaste utkastet efteråt.
  const spara = useCallback(async (keepalive = false) => {
    if (timer.current) clearTimeout(timer.current);
    if (sparar.current) return;
    sparar.current = true;
    try {
      while (aktuell.current !== sparad.current) {
        const utkast = aktuell.current;
        setLage("sparar");
        await sparaAnteckningsblock(organisationId, areaId, utkast, keepalive);
        sparad.current = utkast;
        setSparadKl(klockslag(new Date()));
      }
      setLage("sparat");
    } catch {
      setLage("fel");
    } finally {
      sparar.current = false;
    }
  }, [organisationId, areaId]);

  function andra(nytt: string) {
    setText(nytt);
    aktuell.current = nytt;
    setLage("osparat");
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => void spara(), SPARA_EFTER_MS);
  }

  useEffect(() => {
    function fore(e: BeforeUnloadEvent) {
      if (!sparar.current && aktuell.current === sparad.current) return;
      void spara(true);
      e.preventDefault();
    }
    window.addEventListener("beforeunload", fore);
    return () => {
      window.removeEventListener("beforeunload", fore);
      void spara(true);
    };
  }, [spara]);

  useEffect(() => {
    if (aktiv && oppen) return () => { void spara(); };
  }, [aktiv, oppen, spara]);

  if (!aktiv) return null;

  const statusText =
    lage === "sparar"
      ? "Sparar…"
      : lage === "osparat"
        ? "Ändringar sparas automatiskt…"
        : lage === "fel"
          ? "Kunde inte spara. Försök igen."
          : sparadKl
            ? `Sparat kl. ${sparadKl}`
            : block?.uppdaterad_at
              ? `Senast sparat ${datum(block.uppdaterad_at)}`
              : "Sparas automatiskt medan du skriver.";

  return (
    <SidoPanel
      oppen={oppen}
      onOppna={onOppna}
      onStang={onStang}
      kortNamn={kortNamn}
      harInnehall={Boolean(text.trim())}
    >
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto p-20">
        <p className="mb-16 rounded-8 bg-vattjom-background-100 p-12 text-small">
          Alla med åtkomst till dialogen kan läsa och ändra anteckningarna.
          Använd endast öppen information. Skriv inga personuppgifter eller känsliga uppgifter.
        </p>
        <FormLabel htmlFor="anteckningsblock-text">Löpande anteckningar</FormLabel>
        <Textarea
          id="anteckningsblock-text"
          className="mt-6 min-h-160 w-full flex-1 resize-none leading-relaxed"
          maxLength={200_000}
          value={text}
          onChange={(e) => andra(e.target.value)}
          onBlur={() => void spara()}
          placeholder="Skriv och fyll på över tid — iakttagelser, frågor att följa upp, underlag…"
        />
        <div className="mt-8 flex min-h-[2rem] items-center justify-between gap-12">
          <p
            role="status"
            aria-live="polite"
            className={`text-small ${lage === "fel" ? "text-error-text" : "text-dark-secondary"}`}
          >
            {statusText}
          </p>
          {lage === "fel" && (
            <Button color="vattjom" variant="ghost" onClick={() => void spara()}>
              Spara nu
            </Button>
          )}
        </div>
      </div>
    </SidoPanel>
  );
}
