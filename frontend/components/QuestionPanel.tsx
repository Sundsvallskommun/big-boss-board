"use client";

import { useId, useState } from "react";
import { Check, History, MessagesSquare, Quote, SlidersHorizontal } from "lucide-react";
import type { AreaStatus, DialogueArea, Status } from "@/lib/api";
import { areaIcon } from "./icons";
import { STATUS, type StatusDimension, kortStatus, senastePerDimension } from "./status";
import { Button, FormControl, FormLabel, Textarea } from "@/components/ui";
import { NastaOmradeKnapp, type NastaOmrade } from "./NastaOmrade";

type Feedback = { kind: "ok" | "err"; msg: string } | null;

const STATUS_VAL: Status[] = ["good", "warn", "alert"];

const MANADER = ["jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "okt", "nov", "dec"];
function visaDatum(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!m) return iso;
  const [, ar, man, dag] = m;
  return `${Number(dag)} ${MANADER[Number(man) - 1]} ${ar}`;
}

/** Statusväljare (grön/gul/röd) + kommentar + historik för en (ev. dimension av en) status. */
function StatusSektion({
  historik,
  onSave,
}: {
  historik: AreaStatus[];
  onSave: (status: Status, kommentar: string) => Promise<void>;
}) {
  const uid = useId();
  const [val, setVal] = useState<Status | null>(null);
  const [kommentar, setKommentar] = useState("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);

  async function spara() {
    if (!val) {
      setFeedback({ kind: "err", msg: "Välj en status först." });
      return;
    }
    setBusy(true);
    setFeedback(null);
    try {
      await onSave(val, kommentar.trim());
      setVal(null);
      setKommentar("");
      setFeedback({ kind: "ok", msg: "Status sparad." });
    } catch (e) {
      setFeedback({ kind: "err", msg: e instanceof Error ? e.message : "Något gick fel." });
    } finally {
      setBusy(false);
    }
  }

  const vald = val ? STATUS[val] : null;

  return (
    <div>
      {/* Arbetsytan ligger vit mot sektionens ljusblå botten, så det syns var man gör
          något. Stegnumren speglar frågelistan ovanför: välj, motivera, spara. */}
      <div
        className={`rounded-12 border bg-background-content p-16 transition md:p-20 ${
          vald ? vald.border : "border-hairline"
        }`}
      >
        <div className="flex items-center gap-10">
          <span className="grid h-24 w-24 shrink-0 place-items-center rounded-full bg-vattjom-background-100 font-header text-[12px] font-bold text-vattjom-text-primary">
            1
          </span>
          <span className="eyebrow">Välj status</span>
        </div>

        <div role="radiogroup" aria-label="Status" className="mt-12 grid gap-10 sm:grid-cols-3">
          {STATUS_VAL.map((v) => {
            const os = STATUS[v];
            const active = val === v;
            return (
              <label
                key={v}
                /* Vald status fylls med sin egen färg — det är hela poängen: man ser
                   vilken färg kortet kommer att få innan man sparar. */
                className={`relative inline-flex cursor-pointer items-center justify-center gap-8 rounded-8 border-2 px-12 py-8 text-base font-semibold transition focus-within:outline-solid focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-ring ${
                  active
                    ? `${os.solidAA} ${os.onSolid} border-transparent shadow-md`
                    : `${os.soft} ${os.text} border-transparent hover:border-current`
                }`}
              >
                <input type="radio" name={`status-${uid}`} value={v} checked={active}
                  disabled={busy} onChange={() => setVal(v)} className="sr-only" />
                {/* Vald status fylls helt; ovald bär samma färg i mjuk ton. Bocken gör
                    valet läsbart utan att förlita sig på färgen ensam. */}
                {active ? (
                  <Check size={18} strokeWidth={3} className="shrink-0" aria-hidden="true" />
                ) : (
                  <span
                    className="inline-block h-14 w-14 shrink-0 rounded-full bg-current"
                    aria-hidden="true"
                  />
                )}
                {os.legend}
              </label>
            );
          })}
        </div>

        <div className="mt-16 flex items-center gap-10">
          <span className="grid h-24 w-24 shrink-0 place-items-center rounded-full bg-vattjom-background-100 font-header text-[12px] font-bold text-vattjom-text-primary">
            2
          </span>
          <span className="eyebrow">Motivera kort</span>
        </div>

        <FormControl className="mt-12 w-full">
          <FormLabel htmlFor={`kommentar-${uid}`}>
            {vald ? (
              <span className="inline-flex items-center gap-8">
                Varför
                <span
                  className={`inline-flex items-center gap-6 rounded-full px-10 py-2 text-small font-semibold ${vald.soft} ${vald.text}`}
                >
                  <span className={`inline-block h-8 w-8 rounded-full ${vald.solid}`} aria-hidden="true" />
                  {vald.legend}
                </span>
                ?
              </span>
            ) : (
              "Vad i dialogen ligger bakom bedömningen?"
            )}
          </FormLabel>
          <Textarea
            id={`kommentar-${uid}`}
            value={kommentar}
            disabled={busy}
            onChange={(e) => setKommentar(e.target.value)}
            maxLength={2000}
            rows={2}
            placeholder="Kort motivering till statusen…"
          />
        </FormControl>

        {feedback && (
          <p
            role={feedback.kind === "err" ? "alert" : "status"}
            className={`mt-12 rounded-8 px-12 py-8 text-small ${
              feedback.kind === "err"
                ? "bg-error-background-200 text-error-text"
                : "bg-success-background-200 text-success-text"
            }`}
          >
            {feedback.msg}
          </p>
        )}

        <div className="mt-16 flex flex-wrap items-center gap-x-16 gap-y-10 border-t border-hairline pt-12">
          <Button variant="primary" loading={busy} onClick={spara}>
            Spara status
          </Button>
          <p className="text-small text-dark-secondary">
            {vald ? (
              <>
                Kortet får färgen{" "}
                <b className={vald.text}>{vald.legend.toLowerCase()}</b> och sparningen läggs
                till i historiken.
              </>
            ) : (
              "Sparningen läggs till i historiken — inget skrivs över."
            )}
          </p>
        </div>
      </div>

      {historik.length > 0 && (
        <div className="mt-16">
          <h4 className="eyebrow mb-12 flex items-center gap-8">
            <History size={14} aria-hidden="true" />
            Historik
          </h4>
          <ol className="flex flex-col gap-8">
            {historik.map((h, i) => {
              const hs = STATUS[h.status];
              const isSenaste = i === 0;
              return (
                <li
                  key={h.id}
                  className={`rounded-12 border p-16 ${
                    isSenaste
                      ? `${hs.soft} ${hs.border}`
                      : "border-hairline bg-background-content"
                  }`}
                >
                  <div className="flex items-center justify-between gap-8">
                    <span className={`eyebrow-sm flex items-center gap-6 ${hs.text}`}>
                      <span
                        className={`inline-block h-8 w-8 rounded-full ${hs.solid}`}
                        aria-hidden="true"
                      />
                      {hs.legend}
                      {isSenaste && (
                        <span className="ml-2 rounded-full bg-background-content px-8 py-2 text-dark-secondary">
                          Senaste
                        </span>
                      )}
                    </span>
                    <span className="eyebrow-sm text-dark-secondary">{visaDatum(h.satt_at)}</span>
                  </div>
                  {h.kommentar && (
                    <p
                      className={`mt-8 text-small leading-relaxed ${
                        isSenaste ? "text-dark-primary" : "text-dark-secondary"
                      }`}
                    >
                      {h.kommentar}
                    </p>
                  )}
                </li>
              );
            })}
          </ol>
        </div>
      )}
    </div>
  );
}

/** Dialogpanel för nyckeltal UTAN mätdata (BYGGPLAN §16–17): områdets namn, frågeställningar
 *  och manuellt satt status. Verksamhet delas i flikar (Grunduppdrag/Fullmäktigemål) — kortets
 *  färg styrs av den värsta av dimensionerna. */
export function QuestionPanel({
  item,
  index,
  total,
  nasta,
  historik,
  dimensions,
  onSaveStatus,
}: {
  item: DialogueArea;
  index: number;
  total: number;
  /** Knappen "Nästa område"; saknas när det bara finns ett område. */
  nasta: NastaOmrade | null;
  historik: AreaStatus[];
  dimensions: StatusDimension[] | null;
  onSaveStatus: (status: Status, kommentar: string, dimension: string | null) => Promise<void>;
}) {
  const { area } = item;
  const uid = useId();
  const AreaIcon = areaIcon(area.ikon);
  const fragor = [...area.questions].sort((a, b) => a.ordning - b.ordning);
  const effektiv = kortStatus(historik, dimensions);
  const st = effektiv ? STATUS[effektiv] : null;

  const [aktivFlik, setAktivFlik] = useState<string | null>(dimensions?.[0]?.key ?? null);

  return (
    <section className="reveal divide-y divide-hairline overflow-hidden rounded-12 border border-hairline bg-background-content">
      {/* Panelhuvud — tonas av effektiv (värsta) status om satt, annars neutral vattjom-ton. */}
      <div className={st ? `bg-linear-to-b to-background-content ${st.gradient}` : "bg-vattjom-background-100"}>
        <div className="flex flex-wrap items-start justify-between gap-16 p-16 md:p-20">
          <div className="flex min-w-0 items-start gap-14">
            <span className="grid h-40 w-40 shrink-0 place-items-center rounded-8 border border-hairline bg-background-content text-vattjom-text-primary">
              <AreaIcon size={20} strokeWidth={2} aria-hidden="true" />
            </span>
            <div>
              <div className="eyebrow-sm mb-4">
                Område {index + 1} av {total}
              </div>
              <h2 className="wrap-anywhere hyphens-auto font-header text-h4 font-bold leading-tight tracking-tight">
                {area.namn}
              </h2>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-12">
            {st && (
              <span className={`eyebrow-sm flex shrink-0 items-center gap-6 ${st.text}`}>
                <span className={`inline-block h-8 w-8 rounded-full ${st.solid}`} aria-hidden="true" />
                {st.legend}
              </span>
            )}
            {nasta && <NastaOmradeKnapp {...nasta} />}
          </div>
        </div>
      </div>

      {/* Frågeställningar */}
      <div className="p-16 md:p-20">
        <h3 className="eyebrow mb-16 flex items-center gap-8">
          <MessagesSquare size={14} aria-hidden="true" />
          Frågor att ha dialog kring
        </h3>
        {fragor.length > 0 ? (
          /* Kortet är ett samtalsunderlag, inte en checklista. Frågorna hålls ihop av en
             genomgående linje i stället för en ram per fråga: fyra accentkanter blev ett
             mönster snarare än en accent. Linjen ligger i nummerkolumnen som ett
             flex-syskon och sträcks av innehållet, så den träffar alltid nästa nummer.
             Färgen finns kvar men bara i siffrorna. */
          <ol className="flex flex-col">
            {fragor.map((q, i) => (
              <li key={q.id} className="flex gap-12">
                <div className="flex shrink-0 flex-col items-center">
                  <span className="grid h-24 w-24 place-items-center rounded-full bg-vattjom-surface-primary font-header text-[12px] font-bold text-white">
                    {i + 1}
                  </span>
                  {i < fragor.length - 1 && (
                    <span className="my-4 w-2 flex-1 rounded-full bg-hairline" aria-hidden="true" />
                  )}
                </div>

                <div className={`min-w-0 flex-1 pt-2 ${i < fragor.length - 1 ? "pb-14" : ""}`}>
                  {/* Rubriken säger vad frågan handlar om och står över den, medan
                      "Bygger på" står under — två olika sorters stöd, olika tyngd. */}
                  {q.rubrik && (
                    <p className="eyebrow-sm mb-4 text-vattjom-text-primary">{q.rubrik}</p>
                  )}
                  <p className="text-base font-semibold leading-relaxed text-dark-primary">
                    {q.text}
                  </p>

                  {q.bygger_pa && (
                    <p className="mt-10 flex gap-8 text-small leading-relaxed text-dark-secondary">
                      <Quote size={13} className="mt-4 shrink-0 text-divider" aria-hidden="true" />
                      <span>
                        <span className="eyebrow-sm">Bygger på</span>{" "}
                        <span className="italic">”{q.bygger_pa}”</span>
                      </span>
                    </p>
                  )}
                </div>
              </li>
            ))}
          </ol>
        ) : (
          <p className="text-small leading-relaxed text-dark-secondary">
            Inga frågeställningar tillagda ännu.
          </p>
        )}
      </div>

      {/* Manuell status — en sektion, eller flikar per dimension (Verksamhet).
          Ljusblå botten skiljer bedömningen från frågorna ovanför: det är två olika
          moment, att prata och att sätta betyg. */}
      <div className="bg-vattjom-background-50 p-16 md:p-20">
        <h3 className="eyebrow mb-4 flex items-center gap-8">
          <SlidersHorizontal size={14} aria-hidden="true" />
          Sätt status för området
        </h3>
        <p className="mb-16 text-small leading-relaxed text-dark-secondary">
          Välj en status utifrån dialogen och motivera kort. Varje sparning läggs till i historiken
          {dimensions ? " för respektive flik. Kortets färg följer den värsta av flikarna." : "."}
        </p>

        {dimensions ? (
          <>
            <div role="tablist" aria-label="Statusdimensioner" className="mb-16 flex flex-wrap gap-4 border-b border-divider">
              {dimensions.map((d, i) => {
                const ds = senastePerDimension(historik, d.key);
                const dcol = ds ? STATUS[ds.status] : null;
                const active = aktivFlik === d.key;
                return (
                  <button
                    key={d.key}
                    type="button"
                    role="tab"
                    id={`${uid}-tab-${d.key}`}
                    aria-controls={`${uid}-panel-${d.key}`}
                    aria-selected={active}
                    tabIndex={active ? 0 : -1}
                    onKeyDown={(e) => {
                      const next = e.key === "ArrowRight" ? (i + 1) % dimensions.length
                        : e.key === "ArrowLeft" ? (i - 1 + dimensions.length) % dimensions.length
                        : e.key === "Home" ? 0 : e.key === "End" ? dimensions.length - 1 : null;
                      if (next === null) return;
                      e.preventDefault();
                      setAktivFlik(dimensions[next].key);
                      document.getElementById(`${uid}-tab-${dimensions[next].key}`)?.focus();
                    }}
                    onClick={() => setAktivFlik(d.key)}
                    className={`-mb-px inline-flex items-center gap-8 border-b-2 px-12 py-10 text-base font-semibold transition focus-visible:outline-solid focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring ${
                      active
                        ? "border-vattjom-surface-primary text-dark-primary"
                        : "border-transparent text-dark-secondary hover:text-dark-primary"
                    }`}
                  >
                    <span
                      className={`inline-block h-10 w-10 rounded-full ${dcol ? dcol.solid : "bg-divider"}`}
                      aria-hidden="true"
                    />
                    {d.label}
                  </button>
                );
              })}
            </div>
            {dimensions.map(
              (d) =>
                aktivFlik === d.key && (
                  <div key={d.key} role="tabpanel" id={`${uid}-panel-${d.key}`}
                    aria-labelledby={`${uid}-tab-${d.key}`}>
                  <StatusSektion
                    historik={historik.filter((h) => h.dimension === d.key)}
                    onSave={(status, kommentar) => onSaveStatus(status, kommentar, d.key)}
                  />
                  </div>
                ),
            )}
          </>
        ) : (
          <StatusSektion
            historik={historik.filter((h) => (h.dimension ?? null) === null)}
            onSave={(status, kommentar) => onSaveStatus(status, kommentar, null)}
          />
        )}
      </div>
    </section>
  );
}
