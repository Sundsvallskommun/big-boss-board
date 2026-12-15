"use client";

import { ArrowRight, RotateCcw } from "lucide-react";

/** Vart knappen "Nästa område" leder. `tillBorjan` = sista området, knappen går runt. */
export type NastaOmrade = {
  namn: string;
  tillBorjan: boolean;
  onClick: () => void;
};

/** Markör som Dashboard flyttar fokus till efter bytet, så att man kan stega vidare
 *  med tangentbordet utan att leta upp knappen igen. */
export const NASTA_OMRADE_ATTR = "data-nasta-omrade";

/** Knapp längst upp i panelen som byter till nästa område i ordningen. */
export function NastaOmradeKnapp({ namn, tillBorjan, onClick }: NastaOmrade) {
  const text = tillBorjan ? "Till första området" : "Nästa område";
  return (
    <button
      type="button"
      onClick={onClick}
      {...{ [NASTA_OMRADE_ATTR]: "" }}
      aria-label={`${text}: ${namn}`}
      title={`${text}: ${namn}`}
      className="inline-flex shrink-0 items-center gap-10 rounded-12 bg-vattjom-surface-primary px-24 py-14 text-base font-semibold leading-none text-white transition hover:bg-vattjom-text-primary focus-visible:outline-solid focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
    >
      {tillBorjan && <RotateCcw size={18} strokeWidth={2.4} aria-hidden="true" />}
      {text}
      {!tillBorjan && <ArrowRight size={18} strokeWidth={2.4} aria-hidden="true" />}
    </button>
  );
}
