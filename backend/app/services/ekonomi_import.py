"""Import/upsert av ekonomidata (resultaträkning per förvaltning, mnkr).

Importlogik för API och CLI via import-endpointen (`routers/import_data.py`),
så det bara finns EN väg in i databasen för ekonomi — speglar `hme_import.py`.

Kopplar enheter till organisationer via **masterdata-koden** (`enhet_kod` ↔
`Organisation.kod`), inte via namn. Endast öppen, publik, aggregerad ekonomidata.
"""

from __future__ import annotations

import csv
import io
from datetime import date

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Dialogue, KpiArea, Measurement, Organisation
from app.report_import import report_order
from app.services.ekonomi import bedom_ekonomi, korrigering_for
from app.schemas import EkonomiEnhet, EkonomiImport, EkonomiSeriePunkt, ExportFil, MeasurementOut

# Resultaträkningens mått (RR.005 = Verksamhetens nettokostnad är kortets huvudvärde).
NETTOKOSTNAD = "SK.EK.RR.005"

# Kolumnkod → fältnamn i normaliserad payload.
KOLUMN_FALT = {
    "K14": "budget_helar",
    "K15": "budget_ack",
    "K16": "utfall",
    "K17": "utfall_fg",
    "K18": "prognos",
}

# Klartext för mått-/enhetskoder (CSV-exporten skickar bara koder, inte namn).
MATT_NAMN = {
    "SK.EK.RR.001": "Verksamhetens intäkter",
    "SK.EK.RR.002": "Personalkostnader",
    "SK.EK.RR.003": "Verksamhetens övriga kostnader",
    "SK.EK.RR.004": "Avskrivningar",
    "SK.EK.RR.005": "Verksamhetens nettokostnad",
    "SK.EK.RR.006": "Skattemedel",
    "SK.EK.RR.007": "Finansiella intäkter",
    "SK.EK.RR.008": "Finansiella kostnader",
    "SK.EK.RR.009": "RESULTAT",
}
ENHET_NAMN = {
    "13": "Sundsvalls kommun (totalt)",
    "23": "Vård och omsorg",
    "24": "Barn och utbildning",
    "25": "Miljökontoret",
    "26": "Stadsbyggnadskontoret",
    "27": "Lantmäterikontoret",
    "28": "Kommunstyrelsekontoret",
    "29": "Överförmyndarkontoret",
    "30": "Kultur och fritid",
    "31": "Individ och arbetsmarknad",
}

# Förvaltningsnivån — den enda nivå appen visar. Kommun total (13) har ingen dialog och
# ingår därför inte. Exporten innehåller även sektion och enhet; de filtreras bort vid
# parsningen (se csv_to_payload).
FORVALTNING_KODER = frozenset(ENHET_NAMN) - {"13"}

def report_to_payload(report: dict) -> dict:
    """Rå ekonomirapport (`poster` i long-format) → normaliserad EkonomiImport-payload.

    Grupperar per enhet (niva=förvaltning; kommun total hoppas — saknar dialog), och
    samlar huvudmått (mått × kolumn) samt nettokostnad per verksamhetsområde.
    """
    dataset = report.get("dataset", {}) or {}
    poster = report.get("poster", []) or []

    enheter: dict[str, dict] = {}
    for p in poster:
        if p.get("niva") != "förvaltning":
            continue  # kommun total (13) har ingen dialog
        kod = str(p["enhet_kod"])
        e = enheter.setdefault(
            kod, {"kod": kod, "namn": p["enhet_namn"], "niva": "förvaltning", "matt": {}, "omrade": []}
        )
        varde = p.get("matvarde_mnkr")
        if p.get("matt_typ") == "huvudmått":
            m = e["matt"].setdefault(p["matt_kod"], {"namn": p["matt_namn"]})
            falt = KOLUMN_FALT.get(p["kolumn_kod"])
            if falt:
                m[falt] = varde
        elif p.get("matt_typ") == "nettokostnad_per_område":
            falt = KOLUMN_FALT.get(p["kolumn_kod"])
            # Bara utfall (K16) och ack budget (K15) är intressanta för nedbrytningen.
            if falt in ("utfall", "budget_ack"):
                rad = next((o for o in e["omrade"] if o["omrade_kod"] == p.get("omrade_kod")), None)
                if rad is None:
                    rad = {"omrade_kod": p.get("omrade_kod"), "namn": None}
                    e["omrade"].append(rad)
                rad[falt] = varde

    return {
        "kpi": "ekonomi",
        "period": dataset.get("period", ""),
        "kalla": dataset.get("kalla", "Ekonomisk uppföljning (resultaträkning)"),
        "enheter": list(enheter.values()),
    }


def las_rader(text: str) -> csv.DictReader:
    """DictReader över Qlik-exporten, oavsett om den är komma- eller tabbseparerad.

    Källan levereras i två skepnader: kommaseparerad `.csv` och tabbseparerad `.txt`
    (den senare är formatet den officiella uppföljningen använder). Avgränsaren läses
    av rubrikraden — `csv.Sniffer` gissar fel på filer där fältvärden innehåller punkt
    och bindestreck. Hanterar BOM och CRLF.
    """
    rubrik = text.lstrip("﻿").split("\n", 1)[0]
    delimiter = "\t" if "\t" in rubrik else ","
    return csv.DictReader(io.StringIO(text.lstrip("\ufeff")), delimiter=delimiter)


def csv_to_payload(text: str, kalla: str = "Ekonomisk uppföljning (Qlik-export, CSV)") -> dict:
    """CSV-exporten (Period,Enhet,Mått,Kolumn,Mätvärde) → normaliserad EkonomiImport-payload.

    Exporten bär bara koder (inte namn/typ) — mått-/enhetsnamn slås upp ur MATT_NAMN/ENHET_NAMN,
    och huvudmått vs nettokostnad-per-område avgörs av kodens form (4 vs 5 delar). Hanterar
    BOM, CRLF och både komma- och tabbseparerad export.

    Endast förvaltningsnivån (FORVALTNING_KODER) tas med. Den officiella exporten
    innehåller hela organisationen — förvaltning, sektion och enhet, ~780 enheter — och
    utan filtret hamnar varje sektion i payloaden som en påhittad "förvaltning" som
    upserten sedan hoppar över med `ingen_org_for_kod`. Kommun total (13) hoppas också
    (ingen dialog).
    """
    reader = las_rader(text)
    if not {"Period", "Enhet", "Mått", "Kolumn", "Mätvärde"}.issubset(reader.fieldnames or []):
        raise ValueError("CSV saknar förväntade kolumner (Period, Enhet, Mått, Kolumn, Mätvärde).")

    enheter: dict[str, dict] = {}
    period = ""
    for row in reader:
        kod = (row.get("Enhet") or "").strip()
        if kod not in FORVALTNING_KODER:
            continue
        falt = KOLUMN_FALT.get((row.get("Kolumn") or "").strip())
        if not falt:
            continue
        rad_period = (row.get("Period") or "").strip()
        date.fromisoformat(rad_period)
        if period and rad_period != period:
            raise ValueError("Ekonomifilen innehåller flera rapportperioder. Använd en fil per period.")
        period = rad_period
        matt_kod = (row.get("Mått") or "").strip()
        ravarde = (row.get("Mätvärde") or "").strip()
        try:
            varde = float(ravarde) if ravarde else None
        except ValueError as exc:
            raise ValueError(f"Ogiltigt mätvärde för {kod}, {rad_period}: {ravarde!r}.") from exc

        e = enheter.setdefault(
            kod,
            {"kod": kod, "namn": ENHET_NAMN.get(kod, f"Enhet {kod}"), "niva": "förvaltning", "matt": {}, "omrade": []},
        )
        delar = matt_kod.split(".")
        if len(delar) >= 5:  # SK.EK.RR.005.XX → nettokostnad per område
            if falt in ("utfall", "budget_ack"):
                omrade_kod = delar[-1]
                rad = next((o for o in e["omrade"] if o["omrade_kod"] == omrade_kod), None)
                if rad is None:
                    rad = {"omrade_kod": omrade_kod, "namn": None}
                    e["omrade"].append(rad)
                rad[falt] = varde
        else:  # huvudmått
            m = e["matt"].setdefault(matt_kod, {"namn": MATT_NAMN.get(matt_kod, matt_kod)})
            m[falt] = varde

    if not any(NETTOKOSTNAD in enhet["matt"] for enhet in enheter.values()):
        raise ValueError("Ekonomiexporten saknar nettokostnadsmåttet SK.EK.RR.005.")
    return {"kpi": "ekonomi", "period": period, "kalla": kalla, "enheter": list(enheter.values())}


def _prioritet(namn: str, period: str) -> tuple[bool, str, str]:
    """Ordinarie uttag dag 1–9 efter periodens slut vinner även över senare filer."""
    datum, namn = report_order(namn)
    uttag = date.fromisoformat(datum) if datum else None
    stangning = date.fromisoformat(period)
    ordinarie = bool(
        uttag and 1 <= uttag.day <= 9
        and uttag.year * 12 + uttag.month == stangning.year * 12 + stangning.month + 1
    )
    return ordinarie, uttag.isoformat() if uttag else "", namn


class EkonomiUrval(BaseModel):
    # Ett normaliserat uttag per rapportperiod oavsett hur många dagsfiler som lästs.
    perioder: dict[str, tuple[str, EkonomiImport]] = {}

    def lagg_till(self, filer: list[ExportFil]) -> None:
        for fil in filer:
            rapport = EkonomiImport.model_validate(csv_to_payload(fil.text))
            period = rapport.period
            tidigare = self.perioder.get(period)
            prioritet = _prioritet(fil.namn, period)
            if not tidigare or prioritet > _prioritet(tidigare[0], period):
                self.perioder[period] = (fil.namn, rapport)

    def sammanstall(self) -> EkonomiImport:
        perioder = [rapport.model_dump() for _, rapport in self.perioder.values()]
        return EkonomiImport.model_validate(_sammanstall_serie(perioder))


def csvs_to_serie_payload(
    period_texts: list[str], kalla: str = "Ekonomisk uppföljning (Qlik-export, CSV)"
) -> dict:
    """Flera CSV-perioder → EN normaliserad payload med månadsserie per förvaltning.

    `period_texts`: rå CSV-text, EN per rapportperiod (dagsuttaget som är mest komplett
    för perioden). Senaste periodens matt/omrade blir kortets huvudvärde (headline);
    utöver det får varje enhet en `serie` av nettokostnad (RR.005) över alla perioder,
    kronologiskt. Grafen ritar serien; saknas fler perioder faller den tillbaka på headline.
    """
    return _sammanstall_serie([csv_to_payload(t, kalla) for t in period_texts], kalla)


def _sammanstall_serie(per_period: list[dict], kalla: str = "") -> dict:
    per_period = [p for p in per_period if p.get("period") and p.get("enheter")]
    if not per_period:
        return {"kpi": "ekonomi", "period": "", "kalla": kalla, "enheter": []}

    per_period.sort(key=lambda p: p["period"])  # äldst först → serien går jan→…

    # Nettokostnadsserie per enhet-kod, en punkt per period.
    serie_by_kod: dict[str, list[dict]] = {}
    for p in per_period:
        for e in p["enheter"]:
            netto = e["matt"].get(NETTOKOSTNAD)
            if netto is None:
                continue
            serie_by_kod.setdefault(e["kod"], []).append(
                {
                    "period": p["period"],
                    "budget_helar": netto.get("budget_helar"),
                    "budget_ack": netto.get("budget_ack"),
                    "utfall": netto.get("utfall"),
                    "utfall_fg": netto.get("utfall_fg"),
                    "prognos": netto.get("prognos"),
                }
            )

    senaste_per_kod = {}
    for p in per_period:
        for e in p["enheter"]:
            e["period"] = p["period"]
            senaste_per_kod[e["kod"]] = e
    latest = {**per_period[-1], "enheter": list(senaste_per_kod.values())}
    for e in latest["enheter"]:
        e["serie"] = serie_by_kod.get(e["kod"], [])
    return latest


def _serie_med_period(befintlig: list[dict], enhet: EkonomiEnhet, period: str) -> list[dict]:
    """Uppsertera den här periodens nettokostnad i en redan importerad månadsserie.

    Används vid **enkelperiod-import** (en CSV via `/ekonomi-csv`), där payloaden
    saknar serie. Utan detta skulle en enskild uppladdning nolla hela månadsserien.
    Samma period igen → punkten ersätts (korrigerat dagsuttag vinner).
    """
    netto = enhet.matt.get(NETTOKOSTNAD)
    if netto is None or not period:
        return list(befintlig)
    per_period = {str(p.get("period")): p for p in befintlig if p.get("period")}
    per_period[period] = {
        "period": period,
        "budget_helar": netto.budget_helar,
        "budget_ack": netto.budget_ack,
        "utfall": netto.utfall,
        "utfall_fg": netto.utfall_fg,
        "prognos": netto.prognos,
        "korrigerad": netto.korrigerad,
        "korrigering_orsak": netto.korrigering_orsak,
    }
    return [per_period[p] for p in sorted(per_period)]


def korrigerat_underlag(enhet: EkonomiEnhet, period: str) -> EkonomiEnhet:
    """En dokumenterad rättning följer både huvudvärdet och månadsserien, i alla importvägar."""
    enhet = enhet.model_copy(deep=True)
    netto = enhet.matt.get(NETTOKOSTNAD)
    if netto is not None:
        korr = korrigering_for(enhet.kod, period, netto.budget_helar, netto.prognos)
        if korr:
            netto.prognos = korr.prognos
            netto.korrigerad, netto.korrigering_orsak = True, korr.orsak
    for punkt in enhet.serie:
        korr = korrigering_for(enhet.kod, punkt.period, punkt.budget_helar, punkt.prognos)
        if korr:
            punkt.prognos = korr.prognos
            punkt.korrigerad, punkt.korrigering_orsak = True, korr.orsak
    return enhet


def _measurement_fields(
    enhet: EkonomiEnhet,
    period: str,
    kalla: str,
    befintlig_serie: list[dict] | None = None,
    *, bevara_historik: bool = False,
) -> dict:
    """Bygg mätvärdesfält: nettokostnad mot budget + resultaträkning/områden i details."""
    enhet = korrigerat_underlag(enhet, period)
    netto = enhet.matt.get(NETTOKOSTNAD)
    if netto is None:
        raise ValueError(f"{enhet.namn!r} saknar nettokostnad.")
    bedomning = bedom_ekonomi(netto.budget_helar, netto.prognos)

    resultatrakning = [
        {
            "matt_kod": kod,
            "namn": m.namn,
            "budget_helar": m.budget_helar,
            "budget_ack": m.budget_ack,
            "utfall": m.utfall,
            "utfall_fg": m.utfall_fg,
            "prognos": m.prognos,
            "korrigerad": m.korrigerad,
            "korrigering_orsak": m.korrigering_orsak,
        }
        for kod, m in sorted(enhet.matt.items())
    ]
    omraden = [
        {"omrade_kod": o.omrade_kod, "namn": o.namn, "utfall": o.utfall, "budget_ack": o.budget_ack}
        for o in enhet.omrade
    ]

    # Serieimport (flera perioder) är auktoritativ och ersätter serien. Enkelperiod-import
    # har tom serie i payloaden — då behålls den befintliga och periodens punkt uppserteras.
    serie = [p.model_dump() for p in enhet.serie]
    if serie and bevara_historik:
        per_period = {p["period"]: p for p in befintlig_serie or []}
        per_period.update({p["period"]: p for p in serie})
        serie = [per_period[p] for p in sorted(per_period)]
    if not serie:
        serie = _serie_med_period(befintlig_serie or [], enhet, period)

    return {
        "value_text": bedomning.text,
        "value_num": bedomning.diff,
        "unit": "mnkr",
        "target_text": "Budget i balans",
        "target_num": 0,
        "bar_max": 1,  # Ekonomi visar ingen mätare.
        "status": bedomning.status,
        "trend_dir": None,
        "trend_good": None,
        "trend_text": "",
        "interpretation": bedomning.tolkning,
        "details": {
            "typ": "ekonomi",
            "enhet": "mnkr",
            "kalla": kalla,
            "period": period,
            "resultatrakning": resultatrakning,
            "nettokostnad_per_omrade": omraden,
            # Månadsserie av nettokostnad (RR.005) över året. Tom → grafen visar bara headline.
            "serie": serie,
        },
    }


async def import_ekonomi(
    session: AsyncSession, payload: EkonomiImport, *, bevara_historik: bool = False,
    commit: bool = True,
) -> dict:
    """Upserta ekonomi per förvaltning (matchar Organisation på masterdata-kod)."""
    ekonomi_area = (
        await session.execute(select(KpiArea).filter_by(key="ekonomi"))
    ).scalar_one_or_none()
    if ekonomi_area is None:
        raise RuntimeError("KPI-området 'ekonomi' saknas — referensdata måste seedas först.")

    skapade = uppdaterade = hoppade_over = 0
    rader: list[dict] = []

    for enhet in payload.enheter:
        period = enhet.period or payload.period
        org = (
            await session.execute(select(Organisation).filter_by(kod=enhet.kod))
        ).scalar_one_or_none()
        if org is None:
            rader.append({"namn": enhet.namn, "kod": enhet.kod, "atgard": "ingen_org_for_kod"})
            hoppade_over += 1
            continue

        dialogue = (
            await session.execute(select(Dialogue).filter_by(organisation_id=org.id))
        ).scalars().first()
        if dialogue is None:
            rader.append({"namn": enhet.namn, "kod": enhet.kod, "atgard": "ingen_dialog"})
            hoppade_over += 1
            continue

        m = (
            await session.execute(
                select(Measurement).filter_by(dialogue_id=dialogue.id, kpi_area_id=ekonomi_area.id)
            )
        ).scalar_one_or_none()
        # Befintlig månadsserie plockas fram före uppdateringen — enkelperiod-import
        # ska bygga vidare på den, inte skriva över den med tomt.
        befintlig_serie = list((m.details or {}).get("serie") or []) if m is not None else []
        # Äldre enkelperiodimporter lagrade bara resultaträkningen, ingen serie.
        # Bevara även den senaste punkten när en historisk period fylls på första gången.
        if m is not None and m.details and m.details.get("period"):
            aktuell_period = m.details["period"]
            netto = next((r for r in m.details.get("resultatrakning", [])
                          if r.get("matt_kod") == NETTOKOSTNAD), None)
            if netto and not any(p.get("period") == aktuell_period for p in befintlig_serie):
                befintlig_serie.append(EkonomiSeriePunkt(period=aktuell_period, **netto).model_dump())

        try:
            fields = _measurement_fields(
                enhet, period, payload.kalla, befintlig_serie, bevara_historik=bevara_historik,
            )
            if m is not None and (not enhet.serie or bevara_historik) and (m.details or {}).get("period", "") > period:
                fields = {"details": {**m.details, "serie": fields["details"]["serie"]}}
        except ValueError as exc:
            rader.append({"namn": enhet.namn, "kod": enhet.kod, "atgard": f"Ofullständigt underlag: {exc}"})
            hoppade_over += 1
            continue

        if m is None:
            session.add(Measurement(dialogue_id=dialogue.id, kpi_area_id=ekonomi_area.id, **fields))
            skapade += 1
            atgard = "skapad"
        else:
            for key, val in fields.items():
                setattr(m, key, val)
            uppdaterade += 1
            atgard = "uppdaterad"

        resultat = MeasurementOut.model_validate(m) if m is not None else MeasurementOut(**fields)
        rader.append(
            {
                "namn": enhet.namn,
                "kod": enhet.kod,
                "value": resultat.value_text,
                "status": resultat.status.value if resultat.status else None,
                "atgard": atgard,
            }
        )
        print(f"[ekonomi] {enhet.namn} ({enhet.kod}): [{atgard}]")

    if commit:
        await session.commit()
    print(
        f"[ekonomi] klart: {skapade} skapade, {uppdaterade} uppdaterade, "
        f"{hoppade_over} hoppade över."
    )
    return {"skapade": skapade, "uppdaterade": uppdaterade, "hoppade_over": hoppade_over, "enheter": rader}
