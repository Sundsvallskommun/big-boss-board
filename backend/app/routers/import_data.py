"""Autentiserad dataimport.

Nås publikt via frontend-proxyn (`/api/*`). Kräver import-token (skript/automation)
eller inloggad admin-session (`/api/docs` i webbläsaren) — se `auth/admin_access.py`.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import APIKeyCookie, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.admin_access import AdminAccessRoute
from app.db import get_session
from app.report_import import ReportKind
from app.services import smb_import
from app.smb_contract import SmbPosition, SmbSvar
from app.schemas import (
    EkonomiCsvSerie,
    ExportFiler,
    EkonomiImport,
    EkonomiRapport,
    EkonomiResultat,
    HmeImport,
    HmeRapportImport,
    ImportResultat,
    SjukImport,
    SjukResultat,
    SmbOmgang,
)
from app.services.ekonomi_import import (
    csv_to_payload,
    EkonomiUrval,
    csvs_to_serie_payload,
    import_ekonomi,
    report_to_payload,
)
from app.services.hme_import import import_hme, report_to_payload as hme_report_to_payload
from app.services.sjukfranvaro_import import csv_to_payload as sjuk_csv_to_payload
from app.services.sjukfranvaro_import import import_sjukfranvaro, import_sjukfiler

router = APIRouter(
    prefix="/api/import", tags=["import"], route_class=AdminAccessRoute,
    # Endast OpenAPI (token ELLER session) — behörigheten avgörs av AdminAccessRoute före body.
    dependencies=[
        Depends(HTTPBearer(auto_error=False)),
        Depends(APIKeyCookie(name="bbb_session", scheme_name="AdminSession", auto_error=False)),
    ],
)


@router.post("/hme", response_model=ImportResultat)
async def import_hme_endpoint(
    payload: HmeImport,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Upserta HME per förvaltning (flerårig serie → senaste värde + trend + historik)."""
    return await import_hme(session, payload)


@router.post("/ekonomi", response_model=EkonomiResultat)
async def import_ekonomi_endpoint(
    rapport: EkonomiRapport,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Upserta ekonomi per förvaltning ur den råa resultaträkningsrapporten (long-format)."""
    try:
        payload = EkonomiImport(**report_to_payload(rapport.model_dump()))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await import_ekonomi(session, payload)


@router.post("/ekonomi-csv", response_model=EkonomiResultat)
async def import_ekonomi_csv_endpoint(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Upserta ekonomi från Qlik CSV-export (Period,Enhet,Mått,Kolumn,Mätvärde). Rå CSV i body."""
    try:
        text = (await request.body()).decode("utf-8-sig")
        payload = EkonomiImport(**csv_to_payload(text))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return await import_ekonomi(session, payload)


@router.post("/ekonomi-serie", response_model=EkonomiResultat)
async def import_ekonomi_serie_endpoint(
    body: EkonomiCsvSerie,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Upserta ekonomi ur flera CSV-perioder → månadsserie per förvaltning.

    `perioder`: en rå CSV-text per rapportperiod (senaste, mest kompletta dagsuttaget).
    Senaste perioden blir kortets huvudvärde; serien ritas i nettokostnadsdiagrammet.
    """
    try:
        payload = EkonomiImport(**csvs_to_serie_payload(body.perioder, body.kalla))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return await import_ekonomi(session, payload)


@router.post("/sjukfranvaro-csv", response_model=SjukResultat)
async def import_sjukfranvaro_csv_endpoint(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Upserta sjukfrånvaro från personal-CSV (Period,Enhet,Mått,Kolumn,Mätvärde). Rå CSV i body."""
    try:
        text = (await request.body()).decode("utf-8-sig")
        payload = SjukImport(**sjuk_csv_to_payload(text))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return await import_sjukfranvaro(session, payload)


@router.post("/ekonomi-filer", response_model=EkonomiResultat)
async def import_ekonomi_filer_endpoint(
    body: ExportFiler,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Välj ordinarie dagsuttag och importera månadsserien via API eller CLI."""
    try:
        urval = EkonomiUrval()
        urval.lagg_till(body.filer)
        payload = urval.sammanstall()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await import_ekonomi(session, payload, bevara_historik=True)


@router.post("/hme-rapport", response_model=ImportResultat)
async def import_hme_rapport_endpoint(body: HmeRapportImport, session: AsyncSession = Depends(get_session)) -> dict:
    """Totalindex och valfri separat delindexrapport normaliseras av HME-importens ägare."""
    try:
        payload = HmeImport(**hme_report_to_payload(body.rapport, delindex=body.delindex))
        if not payload.forvaltningar:
            raise ValueError("Hittar inga verksamheter i totalindexrapporten.")
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="Ogiltig HME-rapport: " + str(exc)) from exc
    return await import_hme(session, payload)


@router.post("/sjukfranvaro-filer", response_model=SjukResultat)
async def import_sjukfranvaro_filer_endpoint(body: ExportFiler, session: AsyncSession = Depends(get_session)) -> dict:
    return await import_sjukfiler(session, body.filer)


@router.get("/smb/{typ}", response_model=SmbPosition)
async def smb_position(typ: ReportKind, session: AsyncSession = Depends(get_session)) -> SmbPosition:
    """Senast bekräftade position, utan källdata eller filnamn."""
    return await smb_import.position(session, typ)


@router.post("/smb/{typ}", response_model=SmbSvar)
async def smb_omgang(
    typ: ReportKind, body: SmbOmgang, session: AsyncSession = Depends(get_session),
) -> SmbSvar:
    """En sorterad omgång. Sista omgången publicerar hela urvalet i samma transaktion."""
    try:
        return await smb_import.ta_emot(session, typ, body)
    except smb_import.InaktuellImport:
        raise HTTPException(status_code=409, detail="Importläget har ändrats. Starta om jobbet.") from None
    except ValueError:
        await session.rollback()
        raise HTTPException(status_code=400, detail="Kontrollera rapporturval och organisationskoppling.") from None
