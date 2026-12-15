"""Delade anteckningar per verksamhet och kort. Samma inloggning som dialogen.

Filer strömmas från den råa anropskroppen till en tillfällig fil på den
beständiga volymen. Spara filreferensen först efter en komplett uppladdning.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone

import anyio
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import AnteckningFil, Anteckningsblock, KpiArea, Organisation
from app.schemas import AnteckningFilOut, AnteckningsblockIn, AnteckningsblockOut
from app.services import filer


def krav_pa_fillagring() -> None:
    if not filer.lagring_aktiv():
        raise HTTPException(status_code=503, detail="Fillagringen är inte tillgänglig.")


router = APIRouter(tags=["anteckningar"])
filrouter = APIRouter(dependencies=[Depends(krav_pa_fillagring)])


async def _ta_emot_fil(request: Request, filnamn: str) -> tuple[str, str, int, str]:
    """Strömma kroppen till disk med tak. Returnerar (namn, content_type, storlek,
    lagringsnamn). Anroparen sparar raden — och tar bort filen om det misslyckas."""
    try:
        namn = filer.stada_filnamn(filnamn)
        content_type = filer.content_type_for(namn)
    except filer.FilFel as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    try:
        deklarerad = int(request.headers.get("content-length") or 0)
    except ValueError as e:
        raise HTTPException(status_code=400, detail="Ogiltig filstorlek.") from e
    if deklarerad > filer.MAX_FIL_BYTES:
        raise HTTPException(status_code=413, detail=_for_stor())

    lagringsnamn = filer.nytt_lagringsnamn()
    mal = filer.sokvag(lagringsnamn)
    tmp = mal.with_name(f"{lagringsnamn}.part")
    storlek = 0
    try:
        async with await anyio.open_file(tmp, "wb") as ut:
            async for chunk in request.stream():
                storlek += len(chunk)
                # Content-Length kan saknas eller ljuga — räkna det som faktiskt kommer.
                if storlek > filer.MAX_FIL_BYTES:
                    raise HTTPException(status_code=413, detail=_for_stor())
                await ut.write(chunk)
        if storlek == 0:
            raise HTTPException(status_code=422, detail="Filen är tom.")
        os.replace(tmp, mal)
    except OSError as e:
        raise HTTPException(status_code=503, detail="Kunde inte lagra filen.") from e
    finally:
        tmp.unlink(missing_ok=True)
    return namn, content_type, storlek, lagringsnamn


async def _hamta_eller_skapa_block(
    session: AsyncSession, organisation_id: int, area_id: int
) -> Anteckningsblock:
    """Blocket för (verksamhet, kort); skapas vid första sparningen."""
    block = (
        await session.execute(
            select(Anteckningsblock).filter_by(organisation_id=organisation_id, kpi_area_id=area_id)
        )
    ).scalar_one_or_none()
    if block is not None:
        return block
    if await session.get(Organisation, organisation_id) is None:
        raise HTTPException(status_code=404, detail="Verksamheten hittades inte.")
    if await session.get(KpiArea, area_id) is None:
        raise HTTPException(status_code=404, detail="Området hittades inte.")
    block = Anteckningsblock(organisation_id=organisation_id, kpi_area_id=area_id, text="")
    session.add(block)
    try:
        await session.flush()
    except IntegrityError:
        # Två samtidiga första sparningar: den andra hämtar blocket den första skapade.
        await session.rollback()
        return (
            await session.execute(
                select(Anteckningsblock).filter_by(
                    organisation_id=organisation_id, kpi_area_id=area_id
                )
            )
        ).scalar_one()
    return block


@router.put(
    "/api/organisations/{organisation_id}/kort/{area_id}/anteckningsblock",
    response_model=AnteckningsblockOut,
)
async def spara_anteckningsblock(
    organisation_id: int,
    area_id: int,
    body: AnteckningsblockIn,
    session: AsyncSession = Depends(get_session),
) -> Anteckningsblock:
    """Spara kortets anteckningsblock i sin helhet. Sista sparningen vinner."""
    block = await _hamta_eller_skapa_block(session, organisation_id, area_id)
    block.text = body.text
    block.uppdaterad_at = datetime.now(timezone.utc)
    await session.commit()
    await session.refresh(block)
    return block


@filrouter.post(
    "/api/organisations/{organisation_id}/kort/{area_id}/anteckningsblock/filer",
    response_model=AnteckningFilOut,
    status_code=201,
)
async def upload_blockfil(
    organisation_id: int,
    area_id: int,
    filnamn: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> AnteckningFil:
    """Lägg en fil i kortets anteckningsblock. Kroppen är filens innehåll, oförändrat."""
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(status_code=415, detail="Skicka filen som binärdata.")
    namn, content_type, storlek, lagringsnamn = await _ta_emot_fil(request, filnamn)
    try:
        block = await _hamta_eller_skapa_block(session, organisation_id, area_id)
        row = AnteckningFil(
            anteckningsblock_id=block.id,
            filnamn=namn,
            content_type=content_type,
            storlek=storlek,
            lagringsnamn=lagringsnamn,
        )
        session.add(row)
        await session.commit()
    except Exception:
        filer.ta_bort(lagringsnamn)
        raise
    await session.refresh(row)
    return row


@filrouter.get("/api/filer/{fil_id}")
async def download_fil(fil_id: int, session: AsyncSession = Depends(get_session)) -> FileResponse:
    """Ladda ned en bifogad fil, alltid som nedladdning under sitt originalnamn."""
    row = await session.get(AnteckningFil, fil_id)
    if row is None or not filer.sokvag(row.lagringsnamn).is_file():
        raise HTTPException(status_code=404, detail="Filen hittades inte.")
    return FileResponse(
        filer.sokvag(row.lagringsnamn),
        media_type=row.content_type,
        filename=row.filnamn,
        content_disposition_type="attachment",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@filrouter.delete("/api/filer/{fil_id}", status_code=204)
async def delete_fil(fil_id: int, session: AsyncSession = Depends(get_session)) -> Response:
    """Ta bort en bifogad fil."""
    row = await session.get(AnteckningFil, fil_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Filen hittades inte.")
    lagringsnamn = row.lagringsnamn
    await session.delete(row)
    await session.commit()
    filer.ta_bort(lagringsnamn)
    return Response(status_code=204)


router.include_router(filrouter)


def _for_stor() -> str:
    return f"Filen är för stor (max {filer.MAX_FIL_BYTES // 1_000_000} MB)."
