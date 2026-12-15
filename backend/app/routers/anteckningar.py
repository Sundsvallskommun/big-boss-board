"""Delade textanteckningar per verksamhet och kort."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Anteckningsblock, KpiArea, Organisation
from app.schemas import AnteckningsblockIn, AnteckningsblockOut

router = APIRouter(tags=["anteckningar"])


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
