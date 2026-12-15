"""Delat kontrakt för SMB-jobbet och API:t. Kräver ingen app- eller databasinställning."""
from __future__ import annotations

import re

from pydantic import BaseModel, Field, model_validator

from app.report_import import MAX_DIRECTORY_ENTRIES, ReportKind


REPORT_FILE_PATTERNS: dict[ReportKind, re.Pattern[str]] = {
    "ekonomi": re.compile(
        r"kpidata_RR_förvaltning_[0-9]{4}-[0-9]{2}-[0-9]{2}\.(?:csv|txt)", re.IGNORECASE,
    ),
    "sjukfranvaro": re.compile(
        r"kpidata_Personal_förvaltning_[0-9]{4}-[0-9]{2}-[0-9]{2}\.(?:csv|txt)", re.IGNORECASE,
    ),
}


class SmbPosition(BaseModel):
    revision: str | None = Field(pattern=r"^[a-f0-9]{32}$")
    antal: int = Field(ge=0, le=MAX_DIRECTORY_ENTRIES)
    fingeravtryck: str = Field(pattern=r"^(?:[a-f0-9]{64})?$")
    klar: bool

    @model_validator(mode="after")
    def giltig_position(self):
        if self.antal == 0:
            if self.revision or self.fingeravtryck or self.klar:
                raise ValueError("Felaktig startposition.")
        elif not self.revision or not self.fingeravtryck:
            raise ValueError("Ofullständig importposition.")
        return self


class SmbSvar(SmbPosition):
    resultat: dict[str, int] | None = None
