"""Läs-API för dialoger."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db import get_session
from app.models import (
    Activity,
    Anteckningsblock,
    AreaStatus,
    Dialogue,
    KpiArea,
    Measurement,
    Question,
    SupportFunction,
)
from app.schemas import DialogueArea, DialogueDetail, DialogueSummary, Filregler, KpiAreaOut, QuestionOut
from app.services import filer
from app.services.sjukfranvaro_import import sjuk_kontroll

router = APIRouter(prefix="/api/dialogues", tags=["dialogues"])


def _kpi_area_loader():
    return (
        selectinload(KpiArea.support_function).selectinload(SupportFunction.tools),
        selectinload(KpiArea.questions),
    )


@router.get("", response_model=list[DialogueSummary])
async def list_dialogues(session: AsyncSession = Depends(get_session)) -> list[DialogueSummary]:
    """Lista dialoger med org, chef, period och status."""
    dialogues = (
        (
            await session.execute(
                select(Dialogue).options(
                    selectinload(Dialogue.organisation),
                    selectinload(Dialogue.ansvarig_chef),
                )
            )
        )
        .scalars()
        .all()
    )

    return [
        DialogueSummary(
            id=d.id,
            period=d.period,
            status=d.status,
            organisation=d.organisation,
            ansvarig_chef=d.ansvarig_chef,
        )
        for d in dialogues
    ]


@router.get("/{dialogue_id}", response_model=DialogueDetail)
async def get_dialogue(
    dialogue_id: int, session: AsyncSession = Depends(get_session)
) -> DialogueDetail:
    """Full dialog: områden + mätvärden + verktyg + frågor + aktiviteter.

    Detta är det enda anrop frontend behöver för dashboarden.
    """
    dialogue = (
        await session.execute(
            select(Dialogue)
            .where(Dialogue.id == dialogue_id)
            .options(
                selectinload(Dialogue.organisation),
                selectinload(Dialogue.ansvarig_chef),
                selectinload(Dialogue.measurements)
                .selectinload(Measurement.kpi_area)
                .options(*_kpi_area_loader()),
                selectinload(Dialogue.activities),
            )
        )
    ).scalar_one_or_none()

    if dialogue is None:
        raise HTTPException(status_code=404, detail="Dialogen hittades inte.")

    # Aktiviteter per område, äldst först (skapad-ordning).
    activities_by_area: dict[int, list[Activity]] = {}
    for act in sorted(dialogue.activities, key=lambda a: a.id):
        activities_by_area.setdefault(act.kpi_area_id, []).append(act)

    # Alla KPI-områden returneras — även de utan mätvärde (BYGGPLAN §17: nyckeltal som
    # följs upp genom dialogfrågor i stället för siffror). measurement = None då.
    all_areas = (
        await session.execute(
            select(KpiArea).options(*_kpi_area_loader()).order_by(KpiArea.ordning)
        )
    ).scalars().all()
    meas_by_area = {m.kpi_area_id: m for m in dialogue.measurements}
    # Manuell status-historik per område (BYGGPLAN §16), nyast först.
    historik_by_area: dict[int, list[AreaStatus]] = {}
    for s in (
        await session.execute(
            select(AreaStatus)
            .filter_by(dialogue_id=dialogue_id)
            .order_by(AreaStatus.satt_at.desc(), AreaStatus.id.desc())
        )
    ).scalars():
        historik_by_area.setdefault(s.kpi_area_id, []).append(s)
    # Frågeställningar: verksamhetens egna går före nyckeltalets allmänna. Finns inga egna
    # används de allmänna, så ett nyckeltal aldrig blir utan samtalsstöd. Filtreras här i
    # stället för i frågan — relationen är redan laddad och listorna är någon handfull rader.
    org_id = dialogue.organisation_id

    def _fragor(area: KpiArea) -> list[Question]:
        egna = [q for q in area.questions if q.organisation_id == org_id]
        return sorted(egna or [q for q in area.questions if q.organisation_id is None],
                      key=lambda q: q.ordning)

    def _area_ut(area: KpiArea) -> KpiAreaOut:
        ut = KpiAreaOut.model_validate(area)
        ut.questions = [QuestionOut.model_validate(q) for q in _fragor(area)]
        return ut

    kontroll = await sjuk_kontroll(session, dialogue.organisation.kod)
    areas = [
        DialogueArea(
            area=_area_ut(area),
            measurement=meas_by_area.get(area.id),
            status_historik=historik_by_area.get(area.id, []),
            activities=activities_by_area.get(area.id, []),
            sjuk_kontroll=kontroll if area.key == "sjukfranvaro" else None,
        )
        for area in all_areas
    ]

    anteckningsblock = (
        await session.execute(select(Anteckningsblock).filter_by(organisation_id=org_id))
    ).scalars().all()

    return DialogueDetail(
        id=dialogue.id,
        period=dialogue.period,
        status=dialogue.status,
        skapad_at=dialogue.skapad_at,
        organisation=dialogue.organisation,
        ansvarig_chef=dialogue.ansvarig_chef,
        areas=areas,
        anteckningsblock=anteckningsblock,
        filregler=Filregler(
            max_bytes=filer.MAX_FIL_BYTES, filandelser=list(filer.TILLATNA_TYPER)
        ) if filer.lagring_aktiv() else None,
    )
