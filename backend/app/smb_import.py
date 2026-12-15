"""One bounded SMB import, invoked by an OpenShift CronJob (never by API startup)."""

from __future__ import annotations

import argparse
import json
import ntpath
import os
import stat
import sys
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
from unicodedata import normalize

from pydantic import ValidationError

from app.smb_contract import REPORT_FILE_PATTERNS, SmbPosition, SmbSvar
from app.report_import import (
    MAX_REQUEST_BYTES, FileVersion, ImportFailure, Limits, ReportFile,
    ReportKind, check_name, decode_report, import_endpoint, print_result, report_order,
    request_json, result_counts,
)


@dataclass(frozen=True)
class SMBSource:
    directory: str
    username: str = field(repr=False)
    password: str = field(repr=False)

    def __post_init__(self) -> None:
        parts = self.directory.split("\\")
        if (not self.directory.startswith("\\\\") or len(parts) < 4
                or any(not part or part in {".", ".."} for part in parts[2:])
                or any(c in self.directory for c in "/\r\n\x00")):
            raise ImportFailure("SMB_DIRECTORY måste vara en UNC-sökväg till en delning eller undermapp.")
        if (not self.username.strip() or not self.password
                or self.username.startswith("REPLACE_") or self.password.startswith("REPLACE_")):
            raise ImportFailure("SMB_USERNAME och SMB_PASSWORD måste anges.")

    @property
    def server(self) -> str:
        return self.directory.split("\\")[2]


@dataclass(frozen=True)
class SmbFile:
    name: str
    version: FileVersion
    prefix: str


@contextmanager
def smb_session(source: SMBSource) -> Iterator[None]:
    import smbclient
    from smbprotocol.exceptions import SMBException
    from spnego.exceptions import SpnegoError

    stage = "anslutning"
    try:
        smbclient.register_session(
            source.server, username=source.username, password=source.password,
            auth_protocol="ntlm", encrypt=True, require_signing=True, connection_timeout=15,
        )
        stage = "filläsning"
        yield
    except (OSError, SMBException, SpnegoError, ValueError):
        raise ImportFailure(
            f"SMB-{stage} misslyckades. Kontrollera nät, konto, sökväg och färdigskrivna filer."
        ) from None
    finally:
        try:
            smbclient.reset_connection_cache()
        except (OSError, SMBException):
            raise ImportFailure("SMB-anslutningen kunde inte stängas normalt.") from None


def _version(source: SMBSource, name: str) -> FileVersion:
    import smbclient

    info = smbclient.stat(ntpath.join(source.directory, name), follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode):
        raise ImportFailure("Rapportmappen innehåller en länk eller annan filtyp.")
    return FileVersion(info.st_size, info.st_mtime_ns, info.st_ino)


def list_reports(source: SMBSource, limits: Limits, kind: ReportKind) -> list[SmbFile]:
    """Kontrollera hela katalogen före första anropet. Läs bara filmetadata här."""
    import smbclient

    names: dict[str, str] = {}
    pattern = REPORT_FILE_PATTERNS[kind]
    with closing(smbclient.scandir(source.directory)) as entries:
        for count, entry in enumerate(entries, start=1):
            limits.check_directory_size(count)
            name = normalize("NFC", entry.name)
            if not pattern.fullmatch(name) or not check_name(entry.name):
                continue
            if name in names:
                raise ImportFailure("Samma rapportnamn förekommer flera gånger.")
            names[name] = entry.name
    if not names:
        raise ImportFailure(
            f"Inga rapportfiler för {kind} hittades. Kontrollera sökväg och filnamnsmönster."
        )
    # Samma prefix kräver samma katalog, namn, storlek, ändringstid och filidentitet.
    # En infogad, borttagen eller rättad äldre fil leder till en ny sammanvägning.
    digest = sha256(source.directory.encode())
    files: list[SmbFile] = []
    now = time.time()
    for name in sorted(names, key=report_order):
        version = _version(source, names[name])
        version.check_ready(limits, now)
        digest.update(json.dumps([name, version.size, version.modified_ns, version.inode]).encode())
        files.append(SmbFile(names[name], version, digest.hexdigest()))
    return files


def read_batches(
    source: SMBSource, files: list[SmbFile], limits: Limits,
) -> Iterator[list[ReportFile]]:
    """Behåll högst en omgång och en enskild fil i minnet, även vid JSON-escaping."""
    import smbclient

    batch: list[ReportFile] = []
    total = encoded = 0
    for item in files:
        if len(batch) == limits.max_files or total + item.version.size > limits.max_total_bytes:
            yield batch
            batch = []
            total = encoded = 0
        path = ntpath.join(source.directory, item.name)
        with smbclient.open_file(path, mode="rb", share_access="r") as stream:
            content = stream.read(limits.max_file_bytes + 1)
            after = _version(source, item.name)
        report = decode_report(item.name, content, item.version, after)
        # Räkna även citattecken, tabbar och radbrytningar. Reservera plats för omslaget.
        size = len(json.dumps(report.wire(), ensure_ascii=False).encode()) + 2
        if size + 512 > MAX_REQUEST_BYTES:
            raise ImportFailure(f"En kodad fil på {size} byte ryms inte i {MAX_REQUEST_BYTES} byte.")
        if encoded + size + 512 > MAX_REQUEST_BYTES:
            yield batch
            batch = []
            total = encoded = 0
        batch.append(report)
        total += item.version.size
        encoded += size
    if batch:
        yield batch


def send_batch(
    endpoint: str, token: str, reports: list[ReportFile], *,
    start: int, revision: str | None, fingerprint: str, last: bool,
) -> SmbSvar:
    payload = json.dumps({
        "filer": [report.wire() for report in reports], "start": start,
        "revision": revision, "fingeravtryck": fingerprint, "sista": last,
    }, ensure_ascii=False).encode()
    try:
        reply = SmbSvar.model_validate(request_json(endpoint, token, payload), strict=True)
    except ValidationError:
        raise ImportFailure("Ogiltig bekräftelse från import-API:t.") from None
    if (not reply.revision or reply.revision == revision or reply.antal != start + len(reports)
            or reply.fingeravtryck != fingerprint or reply.klar != last):
        raise ImportFailure("Import-API:t bekräftade inte den skickade omgången.")
    return reply


def run_import(
    source: SMBSource, kind: ReportKind, limits: Limits, *, endpoint: str | None,
    token: str, full: bool,
) -> None:
    files = list_reports(source, limits, kind)
    total = sum(item.version.size for item in files)
    start = 0
    revision = None
    if endpoint:
        try:
            position = SmbPosition.model_validate(request_json(endpoint, token), strict=True)
        except ValidationError:
            raise ImportFailure("Ogiltig position från import-API:t.") from None
        revision = position.revision
        if (not full and 0 < position.antal <= len(files)
                and files[position.antal - 1].prefix == position.fingeravtryck
                and (position.klar or position.antal < len(files))):
            start = position.antal
    print(json.dumps({
        "status": "inventerad", "typ": kind, "filer": len(files), "byte": total,
        "redan_lasta": start, "max_filer_per_omgang": limits.max_files,
        "max_byte_per_omgang": limits.max_total_bytes,
    }, ensure_ascii=False), flush=True)
    if start == len(files):
        print('{"status": "oforandrad"}', flush=True)
        return
    for number, reports in enumerate(read_batches(source, files[start:], limits), start=1):
        end = start + len(reports)
        last = end == len(files)
        fingerprint = files[end - 1].prefix
        print(json.dumps({
            "status": "hämtad", "omgang": number, "filer": len(reports),
            "byte": sum(item.version.size for item in files[start:end]),
        }, ensure_ascii=False), flush=True)
        if endpoint:
            reply = send_batch(
                endpoint, token, reports, start=start, revision=revision,
                fingerprint=fingerprint, last=last,
            )
            revision = reply.revision
            if last:
                counts = result_counts(reply.resultat or {})
                print_result(counts)
                if counts["hoppade_over"] or not (
                    counts["skapade"] + counts["uppdaterade"] or counts.get("filer_for_kontroll")
                ):
                    raise ImportFailure("Kontrollera organisationskoppling och underlag.")
        start = end
        del reports  # Släpp omgången innan generatorn läser nästa.
    if not endpoint:
        print('{"status": "provhämtning_klar", "api_anropat": false}', flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Hämta rapporter från SMB och importera via API.")
    parser.add_argument("--kind", required=True, choices=tuple(REPORT_FILE_PATTERNS))
    parser.add_argument("--dry-run", action="store_true", help="Läs filer utan att anropa import-API:t.")
    parser.add_argument("--full", action="store_true", help="Läs om alla filer från början.")
    args = parser.parse_args()
    try:
        kind: ReportKind = args.kind
        limits = Limits(
            max_files=int(os.environ.get("IMPORT_MAX_FILES", "100")),
            max_file_bytes=int(os.environ.get("IMPORT_MAX_FILE_BYTES", "2000000")),
            max_total_bytes=int(os.environ.get("IMPORT_MAX_TOTAL_BYTES", "8000000")),
            min_age_seconds=int(os.environ.get("IMPORT_MIN_AGE_SECONDS", "300")),
        )
        source = SMBSource(
            directory=os.environ.get("SMB_DIRECTORY", ""),
            username=os.environ.get("SMB_USERNAME", ""),
            password=os.environ.get("SMB_PASSWORD", ""),
        )
        url = os.environ.get("IMPORT_API_URL", "")
        token = os.environ.get("IMPORT_TOKEN", "")
        endpoint = None if args.dry_run else import_endpoint(url, kind, smb=True)
        if endpoint and not token.strip():
            raise ImportFailure("Saknar IMPORT_TOKEN.")
        with smb_session(source):
            run_import(source, kind, limits, endpoint=endpoint, token=token, full=args.full)
    except ImportFailure as exc:
        print(json.dumps({"status": "misslyckad", "fel": str(exc)}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(1) from None
    except ValueError:
        print('{"status": "misslyckad", "fel": "Ogiltig numerisk konfiguration."}', file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
