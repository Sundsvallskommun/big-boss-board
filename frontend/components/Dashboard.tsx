"use client";

import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import Link from "next/link";
import { BrandLockup } from "@/components/BrandLockup";
import { UserMenu } from "@/components/UserMenu";
import { ChevronLeft } from "lucide-react";
import {
  type DialogueDetail,
  type DialogueArea,
  type Activity,
  type ActivityPatch,
  type AreaStatus,
  type Status,
  addAreaStatus,
  createActivity,
  markActivityKlar,
  updateActivity,
  deleteCompletedActivity,
} from "@/lib/api";
import { areaIcon } from "./icons";
import { AREA_DIMENSIONS, STATUS, measurementTokens, kortStatus, type StatusTokens } from "./status";
import { diffLegend, diffText } from "@/lib/ekonomi";
import { AnteckningsblockDock } from "./Anteckningsblock";
import { DetailPanel } from "./DetailPanel";
import { SjukUnderlagPanel } from "./SjukUnderlagPanel";
import { QuestionPanel } from "./QuestionPanel";
import { ActivitiesSection } from "./Activities";
import { NASTA_OMRADE_ATTR, type NastaOmrade } from "./NastaOmrade";

function procent(tal: number, max: number) {
  return Math.min(100, Math.max(0, tal / max * 100));
}

/** Höjd ovanför panelen som det fasta sidhuvudet och den kompakta kortraden tar.
 *  Används som scroll-marginal så att panelens rubrik aldrig hamnar under dem. */
const SCROLL_MARGINAL = "scroll-mt-144";
const SCROLL_MARGINAL_PX = 144;

/** Sant när KPI-stripen har scrollats upp bakom sidhuvudet + kortraden (inte när den ligger
 *  under fönstret). Linjen ligger vid scroll-marginalen, inte vid fönstrets överkant: annars
 *  blev en remsa av de stora korten kvar under sidhuvudet på korta sidor, utan att den
 *  kompakta raden kom fram. Raden täcker remsan när den väl visas. */
function useStripPassed(stripRef: RefObject<HTMLDivElement | null>) {
  const [passed, setPassed] = useState(false);
  useEffect(() => {
    const strip = stripRef.current;
    if (!strip) return;
    const observer = new IntersectionObserver(
      ([entry]) =>
        setPassed(
          !entry.isIntersecting &&
            entry.boundingClientRect.bottom <= (entry.rootBounds?.top ?? 0),
        ),
      { threshold: 0, rootMargin: `-${SCROLL_MARGINAL_PX}px 0px 0px 0px` },
    );
    observer.observe(strip);
    return () => observer.disconnect();
  }, [stripRef]);
  return passed;
}

/** Kompakt kortrad som hänger under sidhuvudet när de stora korten har scrollats bort,
 *  så att området kan bytas var man än är på sidan — utan att scrolla upp först. */
function KortFlikar({
  areas,
  selected,
  ton,
  onValj,
}: {
  areas: DialogueArea[];
  selected: string;
  ton: (item: DialogueArea) => StatusTokens | null;
  onValj: (key: string) => void;
}) {
  return (
    <nav
      aria-label="Byt område"
      className="absolute inset-x-0 top-full border-b border-hairline bg-background-content shadow-xs"
    >
      <ul className="mx-auto flex max-w-[1180px] gap-8 overflow-x-auto px-24 py-8 md:px-32 xl:max-w-[1440px]">
        {areas.map((item) => {
          const { area } = item;
          const Ikon = areaIcon(area.ikon);
          const st = ton(item);
          const isSel = area.key === selected;
          return (
            <li key={area.key} className="shrink-0 md:min-w-0 md:flex-1">
              {/* Samma färger som de stora korten: tonad statusbakgrund + färgad list upptill. */}
              <button
                type="button"
                aria-pressed={isSel}
                onClick={() => onValj(area.key)}
                className={`flex w-full flex-col overflow-hidden rounded-8 border text-left text-small font-semibold leading-tight transition hover:border-dark-primary focus-visible:outline-solid focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring ${
                  st ? st.soft : "bg-background-content"
                } ${isSel ? "border-vattjom-surface-primary card-selected" : "border-hairline"}`}
              >
                <span className={`h-3 w-full ${st ? st.solid : "bg-divider"}`} aria-hidden="true" />
                <span className="flex w-full min-w-0 items-center gap-8 px-8 py-6">
                  <Ikon
                    size={16}
                    strokeWidth={2}
                    aria-hidden="true"
                    className={`shrink-0 ${st ? st.solidText : "text-vattjom-text-primary"}`}
                  />
                  <span className="truncate">{area.short ?? area.namn}</span>
                  {st && <span className="sr-only">, {st.legend}</span>}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

export function Dashboard({
  dialogue,
  sessionUser,
}: {
  dialogue: DialogueDetail;
  /** Inloggad användare (saml-läget) — skickas från server-sidan; null döljer menyn. */
  sessionUser?: { name: string; email: string; role: "admin" | "user" } | null;
}) {
  const { areas } = dialogue;

  const [selected, setSelected] = useState(areas[0]?.area.key ?? "");
  // Aktiviteter per område, initierat från servern; uppdateras vid lägg-till/klarrapport.
  const [activities, setActivities] = useState<Record<string, Activity[]>>(() =>
    Object.fromEntries(areas.map((a) => [a.area.key, a.activities ?? []])),
  );
  // Manuell status-historik per område (§16), nyast först; initierat från servern.
  const [historik, setHistorik] = useState<Record<string, AreaStatus[]>>(() =>
    Object.fromEntries(areas.map((a) => [a.area.key, a.status_historik ?? []])),
  );

  // Om anteckningspanelen är utfälld.
  const [anteckningarOppna, setAnteckningarOppna] = useState(false);
  const stangAnteckningar = useCallback(() => setAnteckningarOppna(false), []);

  const selectedIndex = Math.max(
    0,
    areas.findIndex((a) => a.area.key === selected),
  );
  const current = areas[selectedIndex];
  const stripRef = useRef<HTMLDivElement>(null);

  const stripPassed = useStripPassed(stripRef);

  /** Kortets statusfärg — samma regel som de stora korten. */
  function kortTon(item: DialogueArea): StatusTokens | null {
    const m = item.measurement;
    if (!m) {
      const st = kortStatus(historik[item.area.key] ?? [], AREA_DIMENSIONS[item.area.key] ?? null);
      return st ? STATUS[st] : null;
    }
    return measurementTokens(m.status);
  }

  /** Visar valt område från början: panelens rubrik hamnar direkt under sidhuvudet
   *  och kortraden (scroll-marginalen på #detail). */
  function valjOmrade(key: string, fokusNasta = false) {
    setSelected(key);
    const reducerad = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    // Vänta en bildruta så att den nya panelen hunnit renderas innan vi mäter.
    requestAnimationFrame(() => {
      document
        .getElementById("detail")
        ?.scrollIntoView({ behavior: reducerad ? "auto" : "smooth", block: "start" });
      // Knappen som klickades försvann med den gamla panelen — lägg fokus på samma knapp
      // i den nya, så att man kan stega vidare med tangentbordet.
      if (fokusNasta) {
        document
          .querySelector<HTMLElement>(`#detail [${NASTA_OMRADE_ATTR}]`)
          ?.focus({ preventScroll: true });
      }
    });
  }

  // "Nästa område" i panelen: går i kortens ordning och börjar om efter det sista.
  const nastaItem = areas.length > 1 ? areas[(selectedIndex + 1) % areas.length] : null;
  const nasta: NastaOmrade | null = nastaItem && {
    namn: nastaItem.area.namn,
    tillBorjan: selectedIndex === areas.length - 1,
    onClick: () => valjOmrade(nastaItem.area.key, true),
  };

  async function addActivity(key: string, areaId: number, text: string) {
    const created = await createActivity(dialogue.id, areaId, text);
    setActivities((prev) => ({ ...prev, [key]: [...(prev[key] ?? []), created] }));
  }

  async function markKlar(key: string, activityId: number, notering: string) {
    const updated = await markActivityKlar(activityId, notering);
    setActivities((prev) => ({
      ...prev,
      [key]: (prev[key] ?? []).map((a) => (a.id === activityId ? updated : a)),
    }));
  }

  async function editActivity(key: string, activityId: number, patch: ActivityPatch) {
    const updated = await updateActivity(activityId, patch);
    setActivities((prev) => ({
      ...prev,
      [key]: (prev[key] ?? []).map((a) => (a.id === activityId ? updated : a)),
    }));
  }

  async function deleteActivity(key: string, activityId: number) {
    await deleteCompletedActivity(activityId);
    setActivities((prev) => ({
      ...prev,
      [key]: (prev[key] ?? []).filter((a) => a.id !== activityId),
    }));
  }

  async function sparaStatus(
    key: string,
    areaId: number,
    status: Status,
    kommentar: string,
    dimension: string | null,
  ) {
    const saved = await addAreaStatus(dialogue.id, areaId, status, kommentar, dimension);
    // Lägg nyaste posten först i historiken.
    setHistorik((prev) => ({ ...prev, [key]: [saved, ...(prev[key] ?? [])] }));
  }

  return (
    <>
      {/* ===== Topbar ===== */}
      <header className="sticky top-0 z-30 border-b border-hairline bg-background-content">
        <div className="mx-auto flex max-w-[1180px] items-center justify-between gap-16 px-24 py-16 md:px-32 xl:max-w-[1440px]">
          <BrandLockup kompaktPaMobil />
          <div className="flex min-w-0 items-center gap-16 md:gap-24">
            {/* Vilken verksamhet dialogen gäller — sidans rubrik, men i sidhuvudet så att
                den syns var man än är på sidan och inte tar höjd ovanför korten. */}
            <div className="min-w-0 rounded-8 border border-hairline bg-background-200 px-12 py-4">
              <div className="eyebrow-sm hidden truncate sm:block">Uppföljningsdialog</div>
              <h1 className="line-clamp-2 wrap-anywhere text-small font-semibold leading-tight md:truncate" title={dialogue.organisation.namn}>
                {dialogue.organisation.namn}
              </h1>
            </div>
            <Link
              href="/"
              aria-label="Alla verksamheter"
              className="inline-flex shrink-0 items-center gap-4 rounded-md text-base font-semibold tracking-tight text-dark-secondary transition hover:text-dark-primary focus-visible:outline-solid focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
            >
              <ChevronLeft size={16} aria-hidden="true" />
              <span className="hidden md:inline">Alla verksamheter</span>
            </Link>
            {sessionUser && <UserMenu user={sessionUser} />}
          </div>
        </div>
        {stripPassed && areas.length > 0 && (
          <KortFlikar areas={areas} selected={selected} ton={kortTon} onValj={valjOmrade} />
        )}
      </header>

      <main
        id="huvudinnehall"
        tabIndex={-1}
        className="mx-auto max-w-[1180px] px-24 pb-96 pt-16 outline-hidden md:px-32 md:pt-20 xl:max-w-[1440px]"
      >
        {/* ===== Statusförklaring (rubriken = verksamheten, ligger i sidhuvudet) ===== */}
        <div className="mb-8 hidden items-center justify-end gap-16 md:flex">
          {(["good", "warn", "alert"] as const).map((st) => (
            <span key={st} className="eyebrow-sm flex items-center gap-6">
              <span className={`inline-block h-10 w-10 rounded-full ${STATUS[st].solid}`} />
              {STATUS[st].legend}
            </span>
          ))}
        </div>

        {areas.length === 0 && (
          <p className="mb-32 rounded-12 border border-hairline bg-background-content p-64 text-base text-dark-secondary">
            Det finns inga ansvarsområden att visa för den här dialogen ännu.
          </p>
        )}

        {/* Responsiv KPI-strip: 2 kort på mobil, 3 på mellanstora, alla 6 på en rad på
            breda skärmar (xl) — där breddas även containern så korten får rum. */}
        <div ref={stripRef} className="mb-32 grid grid-cols-2 gap-12 md:grid-cols-3 md:gap-16 xl:grid-cols-6">
          {areas.map((item) => {
            const { area, measurement: m } = item;
            const AreaIcon = areaIcon(area.ikon);
            const isSel = area.key === selected;

            const st = kortTon(item);
            const ekonomi = m?.details?.typ === "ekonomi";
            const matare = m && !ekonomi && m.value_num !== null && m.bar_max > 0
              ? { varde: procent(m.value_num, m.bar_max), mal: procent(m.target_num, m.bar_max) }
              : null;

            return (
              <button
                key={area.key}
                type="button"
                aria-pressed={isSel}
                onClick={() => valjOmrade(area.key)}
                className={`flex flex-col overflow-hidden rounded-12 border text-left transition hover:-translate-y-2 hover:border-dark-primary focus-visible:outline-solid focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring motion-reduce:transition-none ${st?.soft ?? "bg-background-content"} ${
                  isSel ? "border-vattjom-surface-primary card-selected" : "border-hairline"
                }`}
              >
                <span className={`h-4 w-full ${st?.solid ?? "bg-divider"}`} aria-hidden="true" />
                <span className="flex h-full w-full flex-col gap-10 px-10 py-12 md:px-16">
                  <span className="flex items-center gap-8">
                    <span className={`icon-chip grid h-32 w-32 shrink-0 place-items-center rounded-8 bg-background-content ${st?.solidText ?? "text-vattjom-text-primary"}`}>
                      <AreaIcon size={16} strokeWidth={2} aria-hidden="true" />
                    </span>
                    <span className="min-w-0 wrap-anywhere text-small font-semibold leading-tight tracking-tight" title={area.namn}>
                      {area.short ?? area.namn}
                      {area.short && <span className="sr-only">, {area.namn}</span>}
                    </span>
                  </span>
                  {m ? (
                    <span className="block wrap-anywhere font-header text-h3 font-bold leading-tight tracking-tight xl:text-h4">
                      {ekonomi ? diffText(m.value_num) : m.value_text}
                      <span className="sr-only">
                        {ekonomi
                          ? `, prognos minus helårsbudget, ${diffLegend(m.value_num)}`
                          : `, mål ${m.target_text}, ${st?.legend}`}
                      </span>
                    </span>
                  ) : (
                    <span className={`block font-header text-h3 font-bold leading-tight tracking-tight xl:text-h4 ${st?.text ?? "text-dark-secondary"}`}>
                      {st?.legend ?? "Ej satt"}
                    </span>
                  )}
                  {matare && (
                    <span className="meter mt-auto block">
                      <span className={`meter-fill block ${st?.solid}`} style={{ width: `${matare.varde}%` }} />
                      <span className="meter-target" style={{ left: `calc(${matare.mal}% - 1px)` }} />
                    </span>
                  )}
                </span>
              </button>
            );
          })}
        </div>

        {/* ===== Dialogpanel ===== */}
        <div id="detail" className={SCROLL_MARGINAL}>
          {current && <SjukUnderlagPanel item={current} />}
          {current &&
            (current.measurement ? (
              <DetailPanel
                key={current.area.key}
                item={current}
                index={selectedIndex}
                total={areas.length}
                activities={activities[current.area.key] ?? []}
                nasta={nasta}
              />
            ) : (
              <QuestionPanel
                key={current.area.key}
                item={current}
                index={selectedIndex}
                total={areas.length}
                nasta={nasta}
                historik={historik[current.area.key] ?? []}
                dimensions={AREA_DIMENSIONS[current.area.key] ?? null}
                onSaveStatus={(status, kommentar, dimension) =>
                  sparaStatus(current.area.key, current.area.id, status, kommentar, dimension)
                }
              />
            ))}
          {current && (
            <ActivitiesSection
              key={`aktiviteter-${current.area.key}`}
              activities={activities[current.area.key] ?? []}
              onAddActivity={(text) => addActivity(current.area.key, current.area.id, text)}
              onMarkKlar={(activityId, notering) => markKlar(current.area.key, activityId, notering)}
              onEditActivity={(activityId, patch) => editActivity(current.area.key, activityId, patch)}
              onDeleteActivity={(activityId) => deleteActivity(current.area.key, activityId)}
            />
          )}
        </div>
        {/* Utkast och pågående sparningar lever kvar när man växlar kort. */}
        {areas.map(({ area }) => (
          <AnteckningsblockDock
            key={`${dialogue.organisation.id}-${area.id}`}
            aktiv={area.id === current?.area.id}
            oppen={anteckningarOppna}
            onOppna={() => setAnteckningarOppna(true)}
            onStang={stangAnteckningar}
            organisationId={dialogue.organisation.id}
            areaId={area.id}
            kortNamn={area.namn}
            block={dialogue.anteckningsblock?.find((b) => b.kpi_area_id === area.id)}
            filregler={dialogue.filregler}
          />
        ))}
      </main>
    </>
  );
}
