"""Lagring av filer som bifogas anteckningar.

Filerna ligger på en egen namngiven volym (`FILER_DIR`, `/data/filer` i Compose) under ett
slumpat lagringsnamn — originalnamnet finns bara i databasen och styr aldrig sökvägen.
Typen bestäms av filändelsen mot en vitlista, inte av vad klienten påstår, och filerna
serveras alltid som nedladdning (`attachment`), så en uppladdad fil kan aldrig köras
som sida i appens origin.
"""

from __future__ import annotations

import os
import secrets
import unicodedata
from pathlib import Path

from app.config import get_settings

#: Största tillåtna fil. Proxyn har samma tak för uppladdningsvägen.
MAX_FIL_BYTES = 20_000_000

#: Tillåtna filändelser → den Content-Type filen serveras med.
TILLATNA_TYPER: dict[str, str] = {
    "pdf": "application/pdf",
    "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xls": "application/vnd.ms-excel",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "ppt": "application/vnd.ms-powerpoint",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "odt": "application/vnd.oasis.opendocument.text",
    "ods": "application/vnd.oasis.opendocument.spreadsheet",
    "odp": "application/vnd.oasis.opendocument.presentation",
    "rtf": "application/rtf",
    "txt": "text/plain; charset=utf-8",
    "csv": "text/csv; charset=utf-8",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
}


class FilFel(ValueError):
    """Filen kan inte tas emot — meddelandet visas för användaren."""


def lagring_aktiv() -> bool:
    katalog = Path(get_settings().filer_dir)
    return katalog.is_absolute() and katalog.is_dir() and os.access(katalog, os.W_OK)


def stada_filnamn(raw: str) -> str:
    """Originalnamnet som det visas och laddas ned: utan sökväg och styrtecken, max 255."""
    namn = unicodedata.normalize("NFC", raw).replace("\\", "/").rsplit("/", 1)[-1]
    namn = "".join(c for c in namn if unicodedata.category(c)[0] != "C").strip()
    if not namn or namn in {".", ".."}:
        raise FilFel("Filen saknar namn.")
    if len(namn) > 255:
        raise FilFel("Filnamnet får ha högst 255 tecken.")
    return namn


def content_type_for(filnamn: str) -> str:
    andelse = filnamn.rpartition(".")[2].lower() if "." in filnamn else ""
    typ = TILLATNA_TYPER.get(andelse)
    if typ is None:
        raise FilFel(
            "Filtypen stöds inte. Ladda upp PDF, Office- eller OpenDocument-filer, "
            "text, CSV eller bilder."
        )
    return typ


def nytt_lagringsnamn() -> str:
    return secrets.token_hex(16)


def sokvag(lagringsnamn: str) -> Path:
    # Lagringsnamnet sätts alltid av servern (hex), men kontrollera ändå att det inte kan
    # peka ut ur katalogen.
    if not lagringsnamn.isalnum():
        raise ValueError("Ogiltigt lagringsnamn.")
    katalog = Path(get_settings().filer_dir)
    if not katalog.is_absolute():
        raise FilFel("Fillagring är inte konfigurerad.")
    return katalog / lagringsnamn


def ta_bort(lagringsnamn: str) -> None:
    """Ta bort en lagrad fil. En fil som redan saknas är inget fel."""
    try:
        os.unlink(sokvag(lagringsnamn))
    except FileNotFoundError:
        pass
