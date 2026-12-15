"""SQLAlchemy-modeller (2.0, typed) för Big Boss Board.

Referenstabeller (organisation, person, support_function, tool, kpi_area, question)
gör innehållet redigerbart utan kodändring. Transaktionstabeller (dialogue,
measurement, activity) bär själva uppföljningen.

Endast öppen och publik information — inga personuppgifter (även dummydata är fiktiv).
"""

from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from pydantic import JsonValue

from app.db import Base


class Status(str, enum.Enum):
    """KPI-status, skild från färg (färgsättning sker i frontend mot designsystemet)."""

    good = "good"
    warn = "warn"
    alert = "alert"


class TrendDir(str, enum.Enum):
    up = "up"
    down = "down"


class Organisation(Base):
    __tablename__ = "organisation"

    id: Mapped[int] = mapped_column(primary_key=True)
    namn: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    # Masterdata-organisationsid (kommunens katalog). Kanonisk nyckel som alla dataset
    # kopplar mot. Nullable: enheter utanför masterdatan (t.ex. bolag) saknar kod.
    kod: Mapped[str | None] = mapped_column(String(16), unique=True, index=True, nullable=True)
    # Är verksamheten en förvaltning, eller en av koncernens övriga verksamheter
    # (Stadsbacken, Medelpads Räddningstjänstförbund)? Styr grupperingen på startsidan.
    # Skilt från `dialogbaserad` i mastern, som handlar om huruvida mätdata finns:
    # en verksamhet kan få data utan att för den skull bli en förvaltning.
    ar_forvaltning: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))

    dialogues: Mapped[list[Dialogue]] = relationship(back_populates="organisation")


class Person(Base):
    __tablename__ = "person"

    id: Mapped[int] = mapped_column(primary_key=True)
    namn: Mapped[str] = mapped_column(String(200))
    roll: Mapped[str] = mapped_column(String(200))
    initialer: Mapped[str] = mapped_column(String(8))


class SupportFunction(Base):
    """Stödfunktion (Ekonomi, HR, Kommunikation, Verksamhet, Digitalisering)."""

    __tablename__ = "support_function"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    namn: Mapped[str] = mapped_column(String(120))
    ikon: Mapped[str] = mapped_column(String(64))

    tools: Mapped[list[Tool]] = relationship(
        back_populates="support_function", order_by="Tool.ordning"
    )
    kpi_areas: Mapped[list[KpiArea]] = relationship(back_populates="support_function")


class Tool(Base):
    """Post i verktygslådan, kopplad till en stödfunktion."""

    __tablename__ = "tool"

    id: Mapped[int] = mapped_column(primary_key=True)
    support_function_id: Mapped[int] = mapped_column(ForeignKey("support_function.id"))
    namn: Mapped[str] = mapped_column(String(160))
    ordning: Mapped[int] = mapped_column(Integer, default=0)

    support_function: Mapped[SupportFunction] = relationship(back_populates="tools")


class KpiArea(Base):
    """Ett av nyckeltalsområdena (referensdata)."""

    __tablename__ = "kpi_area"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    namn: Mapped[str] = mapped_column(String(160))
    short: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ikon: Mapped[str] = mapped_column(String(64))
    lower_better: Mapped[bool] = mapped_column(Boolean, default=False)
    support_function_id: Mapped[int] = mapped_column(ForeignKey("support_function.id"))
    ordning: Mapped[int] = mapped_column(Integer, default=0)
    # Valfri faktaruta om nyckeltalet (t.ex. tolkningshjälp/datakvalitet), visas i dialogpanelen.
    info: Mapped[str | None] = mapped_column(Text, nullable=True)

    support_function: Mapped[SupportFunction] = relationship(back_populates="kpi_areas")
    questions: Mapped[list[Question]] = relationship(
        back_populates="kpi_area", order_by="Question.ordning"
    )


class Question(Base):
    """Samtalsstöd (fråga) per område."""

    __tablename__ = "question"

    id: Mapped[int] = mapped_column(primary_key=True)
    kpi_area_id: Mapped[int] = mapped_column(ForeignKey("kpi_area.id"))
    # None = allmän fråga som gäller alla verksamheter. Ett värde = frågan visas bara för
    # den verksamheten, och ersätter då nyckeltalets allmänna frågor. Används för
    # verksamheter utan mätdata, där en fråga om "nuläget mot prognos" inte går att svara på.
    organisation_id: Mapped[int | None] = mapped_column(
        ForeignKey("organisation.id"), nullable=True, index=True
    )
    # Kort etikett över frågan ("Uppdraget", "Risker och avvikelser"). Säger vad frågan
    # handlar om utan att vara en del av den. None för frågor som klarar sig utan.
    rubrik: Mapped[str | None] = mapped_column(String(120), nullable=True)
    text: Mapped[str] = mapped_column(Text)
    # Påståendet ur medarbetarenkäten som frågan är härledd ur. Frågan är vad chefen ska
    # prata om, påståendet är vad medarbetarna svarat på — de visas med olika tyngd.
    bygger_pa: Mapped[str | None] = mapped_column(Text, nullable=True)
    ordning: Mapped[int] = mapped_column(Integer, default=0)

    kpi_area: Mapped[KpiArea] = relationship(back_populates="questions")


class Dialogue(Base):
    """En uppföljningsdialog (org + ansvarig chef + period)."""

    __tablename__ = "dialogue"

    id: Mapped[int] = mapped_column(primary_key=True)
    organisation_id: Mapped[int] = mapped_column(ForeignKey("organisation.id"))
    ansvarig_chef_id: Mapped[int] = mapped_column(ForeignKey("person.id"))
    period: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default="pagaende")
    skapad_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    organisation: Mapped[Organisation] = relationship(back_populates="dialogues")
    ansvarig_chef: Mapped[Person] = relationship()
    measurements: Mapped[list[Measurement]] = relationship(back_populates="dialogue")
    activities: Mapped[list[Activity]] = relationship(back_populates="dialogue")


class Measurement(Base):
    """Utfall per område och dialog."""

    __tablename__ = "measurement"
    __table_args__ = (UniqueConstraint("dialogue_id", "kpi_area_id", name="uq_measurement_area"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    dialogue_id: Mapped[int] = mapped_column(ForeignKey("dialogue.id"))
    kpi_area_id: Mapped[int] = mapped_column(ForeignKey("kpi_area.id"))
    value_text: Mapped[str] = mapped_column(String(64))
    value_num: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(32), default="")
    target_text: Mapped[str] = mapped_column(String(64))
    target_num: Mapped[float] = mapped_column(Float)
    bar_max: Mapped[float] = mapped_column(Float, default=100)
    status: Mapped[Status | None] = mapped_column(Enum(Status, name="status"), nullable=True)
    # Trend är null när jämförelseperiod saknas (t.ex. HME med endast ett mätår).
    trend_dir: Mapped[TrendDir | None] = mapped_column(Enum(TrendDir, name="trend_dir"), nullable=True)
    trend_good: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    trend_text: Mapped[str] = mapped_column(String(120))
    interpretation: Mapped[str] = mapped_column(Text)
    # Valfri nedbrytning (t.ex. HME: delindex + chef/medarbetare-segment). Null för övriga KPI:er.
    details: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    dialogue: Mapped[Dialogue] = relationship(back_populates="measurements")
    kpi_area: Mapped[KpiArea] = relationship()


class SjukUnderlag(Base):
    """Bevarad fil som inte får påverka R12. Samma innehåll sparas bara en gång per namn."""

    __tablename__ = "sjuk_underlag"
    __table_args__ = (UniqueConstraint("filnamn", "sha256", name="uq_sjuk_underlag_fil"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    filnamn: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64))
    innehall: Mapped[str] = mapped_column(Text, deferred=True)
    status: Mapped[str] = mapped_column(String(32))
    # Validerad förhandsvisning; originalet ovan bevarar även ej tolkade mått.
    enheter: Mapped[list[dict[str, JsonValue]]] = mapped_column(JSONB)
    aktuell: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    skapad_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Activity(Base):
    """Aktivitet/åtgärd per område och dialog. Flera per (dialog, område).

    Chefen lägger till aktiviteter fritt och klarrapporterar dem med en notering.
    Ersätter den tidigare överenskommelse-/genomgången-modellen.
    """

    __tablename__ = "activity"

    id: Mapped[int] = mapped_column(primary_key=True)
    dialogue_id: Mapped[int] = mapped_column(ForeignKey("dialogue.id"))
    kpi_area_id: Mapped[int] = mapped_column(ForeignKey("kpi_area.id"))
    text: Mapped[str] = mapped_column(Text)
    klar: Mapped[bool] = mapped_column(Boolean, default=False)
    klar_notering: Mapped[str | None] = mapped_column(Text, nullable=True)
    skapad_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    klar_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    dialogue: Mapped[Dialogue] = relationship(back_populates="activities")
    kpi_area: Mapped[KpiArea] = relationship()


class Anteckningsblock(Base):
    """Delade anteckningar: ett enda löpande dokument per verksamhet och kort,
    som skrivs och redigeras över tid. Filerna listas under texten. Knyts till verksamheten
    och inte till dialogen, så anteckningarna följer med mellan dialogtillfällena.

    Skapas först när något sparas (text eller fil). Senaste sparningen gäller."""

    __tablename__ = "anteckningsblock"
    __table_args__ = (
        UniqueConstraint("organisation_id", "kpi_area_id", name="uq_anteckningsblock_kort"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organisation_id: Mapped[int] = mapped_column(ForeignKey("organisation.id", ondelete="CASCADE"))
    kpi_area_id: Mapped[int] = mapped_column(ForeignKey("kpi_area.id", ondelete="CASCADE"))
    text: Mapped[str] = mapped_column(Text, default="", server_default="")
    skapad_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    uppdaterad_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    filer: Mapped[list[AnteckningFil]] = relationship(
        lazy="selectin", order_by="AnteckningFil.id", cascade="all, delete-orphan",
        passive_deletes=True,
    )


class AnteckningFil(Base):
    """Fil bifogad till ett anteckningsblock. Innehållet ligger på disk (`services/filer.py`) under ett slumpat
    `lagringsnamn`; originalnamnet finns bara här."""

    __tablename__ = "anteckning_fil"
    id: Mapped[int] = mapped_column(primary_key=True)
    anteckningsblock_id: Mapped[int] = mapped_column(
        ForeignKey("anteckningsblock.id", ondelete="CASCADE"), index=True
    )
    filnamn: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(160))
    storlek: Mapped[int] = mapped_column(Integer)
    lagringsnamn: Mapped[str] = mapped_column(String(64), unique=True)
    skapad_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AreaStatus(Base):
    """Manuellt satt status för ett nyckeltal utan mätdata (BYGGPLAN §16), per dialog
    (dvs per förvaltning) och område. Chefen sätter grön/gul/röd + valfri kommentar.
    Append-only historik: varje ny status blir en ny rad; senaste raden gäller."""

    __tablename__ = "area_status"
    __table_args__ = (Index("ix_area_status_dialogue_area", "dialogue_id", "kpi_area_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    dialogue_id: Mapped[int] = mapped_column(ForeignKey("dialogue.id"))
    kpi_area_id: Mapped[int] = mapped_column(ForeignKey("kpi_area.id"))
    # Underdimension för nyckeltal som delas upp (Verksamhet: "grunduppdrag"/"fullmaktigemal").
    # None för nyckeltal med en enda status (Digital, Kommunikativt). Historik per dimension.
    dimension: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[Status] = mapped_column(Enum(Status, name="status"))
    kommentar: Mapped[str | None] = mapped_column(Text, nullable=True)
    satt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    kpi_area: Mapped[KpiArea] = relationship()


class Submission(Base):
    """Inkommen synpunkt/fråga/aktivitet från en projektdeltagare (inkorgen/intake).

    Lämnas in som fri text via det publika formuläret (gatat av access-koden) och
    hamnar i en EGEN kö — den rör aldrig de kurerade kolumnerna på status-sidan.
    Arbetsgruppen läser, knådar och publicerar manuellt. Endast öppen och publik
    information (dataregeln gäller även här — inga personuppgifter).
    """

    __tablename__ = "submission"

    id: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    # Triage-läge som arbetsgruppen sätter: ny (oläst) | granskad | publicerad | arkiverad.
    status: Mapped[str] = mapped_column(String(32), default="ny", server_default="ny", index=True)
    # Intern triage-notering (visas aldrig publikt).
    notering: Mapped[str | None] = mapped_column(Text, nullable=True)
    skapad_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    uppdaterad_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class StatusFraga(Base):
    """Kurerat frågekort på status-sidan (Fas B — flyttat från hårdkodad frontend-fil).

    Motsvarar `Fraga`/`OvergripandeFraga` i den gamla `data.ts`. Öppen vs besvarad
    HÄRLEDS av om `svar` finns; `kategori` skiljer vanlig fråga från övergripande.
    Skapas/redigeras via token-skyddat admin-API och publiceras manuellt (`publicerad`
    styr om kortet syns publikt). `submission_id` bär härkomsten från inkorgen.
    Endast öppen och publik information (dataregeln gäller).
    """

    __tablename__ = "status_fraga"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Publikt referensnummer "#N" — globalt unikt, återanvänds aldrig (server sätter max+1).
    nummer: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    # "fraga" = vanlig fråga (öppen/besvarad) | "overgripande" = hanteras utanför projektet.
    kategori: Mapped[str] = mapped_column(String(32), default="fraga", server_default="fraga")
    fraga: Mapped[str] = mapped_column(Text)
    bakgrund: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Svaret/beslutet. Finns det → kortet visas som besvarat.
    svar: Mapped[str | None] = mapped_column(Text, nullable=True)
    forum: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # ISO-datum (YYYY-MM-DD) som fritext — frontend formaterar (undviker tidszon vid SSR).
    datum: Mapped[str | None] = mapped_column(String(32), nullable=True)
    forslag: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Längre fördjupning ("Visa mer"), en post per stycke.
    mer: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    ordning: Mapped[int] = mapped_column(Integer, default=0)
    publicerad: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", index=True
    )
    submission_id: Mapped[int | None] = mapped_column(
        ForeignKey("submission.id"), nullable=True
    )
    skapad_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    uppdaterad_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    publicerad_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Statusrapport(Base):
    """Daterad lägesrapport på status-sidan (Fas B — flyttad från hårdkodad frontend-fil)."""

    __tablename__ = "statusrapport"

    id: Mapped[int] = mapped_column(primary_key=True)
    # ISO-datum (YYYY-MM-DD) som fritext, se StatusFraga.datum.
    datum: Mapped[str] = mapped_column(String(32))
    rubrik: Mapped[str] = mapped_column(String(300))
    text: Mapped[str] = mapped_column(Text)
    # Valfria punkter (en post per rad).
    punkter: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # Valfria återstående aktiviteter — egen sektion i kortet, samma format som punkter.
    aterstaende: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    ordning: Mapped[int] = mapped_column(Integer, default=0)
    publicerad: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", index=True
    )
    skapad_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    uppdaterad_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
