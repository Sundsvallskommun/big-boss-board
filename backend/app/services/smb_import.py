"""Publicera ett sorterat SMB-underlag först när sista omgången är godkänd."""

from __future__ import annotations

from unicodedata import normalize
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.models import KpiArea, SmbImport
from app.report_import import MAX_DIRECTORY_ENTRIES, ReportKind, report_order
from app.schemas import SmbOmgang
from app.smb_contract import REPORT_FILE_PATTERNS, SmbPosition, SmbSvar
from app.services.ekonomi_import import EkonomiUrval, import_ekonomi
from app.services.sjukfranvaro_import import SjukUrval


class InaktuellImport(Exception):
    """En annan körning har hunnit skriva. Nästa körning hämtar aktuell position."""


async def position(session: AsyncSession, typ: ReportKind) -> SmbPosition:
    rad = await session.get(SmbImport, typ)
    if rad is None:
        return SmbPosition(revision=None, antal=0, fingeravtryck="", klar=False)
    return SmbPosition.model_validate(rad, from_attributes=True)


def _kontrollera_ordning(typ: ReportKind, omgang: SmbOmgang, tidigare: str) -> str:
    if omgang.start + len(omgang.filer) > MAX_DIRECTORY_ENTRIES:
        raise ValueError("För många rapportfiler.")
    for fil in omgang.filer:
        namn = normalize("NFC", fil.namn)
        if not REPORT_FILE_PATTERNS[typ].fullmatch(namn):
            raise ValueError("Fel rapporttyp.")
        if tidigare and report_order(namn) <= report_order(tidigare):
            raise ValueError("Rapportfilerna måste vara unika och sorterade.")
        tidigare = namn
    return tidigare


async def ta_emot(session: AsyncSession, typ: ReportKind, omgang: SmbOmgang) -> SmbSvar:
    # KPI-raden finns även före första körningen. Lås bara under den här
    # transaktionen, aldrig medan filservern läses mellan två API-anrop.
    if await session.scalar(select(KpiArea.id).filter_by(key=typ).with_for_update()) is None:
        raise ValueError("KPI-området saknas.")
    rad = await session.get(
        SmbImport, typ, options=[undefer(SmbImport.urval)], populate_existing=True,
    )
    if omgang.revision != (rad.revision if rad else None):
        raise InaktuellImport
    if omgang.start and (not rad or rad.antal != omgang.start):
        raise InaktuellImport
    if rad is None:
        rad = SmbImport(typ=typ)
    sista_namn = _kontrollera_ordning(typ, omgang, rad.sista_namn if omgang.start else "")
    sparat = rad.urval if omgang.start else {}
    resultat = None
    if typ == "ekonomi":
        ekonomi = EkonomiUrval.model_validate(sparat)
        ekonomi.lagg_till(omgang.filer)
        if omgang.sista:
            resultat = await import_ekonomi(
                session, ekonomi.sammanstall(), bevara_historik=True, commit=False,
            )
        rad.urval = ekonomi.model_dump(mode="json")
    else:
        sjuk = SjukUrval.model_validate(sparat)
        await sjuk.lagg_till(session, omgang.filer)
        if omgang.sista:
            resultat = await sjuk.publicera(session)
        rad.urval = sjuk.model_dump(mode="json")

    raknare = None
    if resultat is not None:
        raknare = {k: v for k, v in resultat.items() if type(v) is int}
        if raknare["hoppade_over"] or not (
            raknare["skapade"] + raknare["uppdaterade"] or raknare.get("filer_for_kontroll")
        ):
            raise ValueError("Organisationer saknas eller inget kunde importeras.")

    rad.revision = uuid4().hex
    rad.antal = omgang.start + len(omgang.filer)
    rad.fingeravtryck = omgang.fingeravtryck
    rad.sista_namn = sista_namn
    rad.klar = omgang.sista
    session.add(rad)
    svar = SmbSvar.model_validate(rad, from_attributes=True)
    svar.resultat = raknare
    await session.commit()
    return svar
