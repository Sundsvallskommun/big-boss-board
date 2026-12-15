"""Schemalagd filimport genom det autentiserade API:t, utan nät eller riktiga rapporter."""
from __future__ import annotations

import asyncio
import json
from datetime import date, timedelta

import pytest
import smbclient
from sqlalchemy import select

from app import smb_import
from app.models import Measurement, SjukUnderlag
from app.report_import import ImportFailure, Limits
from app.smb_import import SMBSource
from tests import test_product_imports, test_report_import
from tests.test_ekonomi_import import export
from tests.test_product_imports import personnel
from tests.test_report_import import report_file

db = test_product_imports.db
import_client = test_product_imports.import_client
smb_directory = test_report_import.smb_directory

SOURCE = SMBSource(r"\\server\share", "test", "dummy")
SICK = "kpidata_Personal_förvaltning_"
RR = "kpidata_RR_förvaltning_"


@pytest.fixture
async def run_job(import_client, smb_directory, monkeypatch):
    """Ersätt HTTP-transporten med ASGI. Behåll riktiga kontrakt, SQL och filläsning."""
    loop = asyncio.get_running_loop()

    def request(endpoint, token, payload=None):
        response = asyncio.run_coroutine_threadsafe(
            import_client.request("GET" if payload is None else "POST", endpoint,
                                  content=payload, headers={"Content-Type": "application/json"}),
            loop,
        ).result(timeout=10)
        assert response.status_code == 200, response.status_code
        return response.json()

    monkeypatch.setattr(smb_import, "request_json", request)

    async def run(kind="sjukfranvaro", *, limits=Limits(), full=False):
        await asyncio.to_thread(
            smb_import.run_import, SOURCE, kind, limits,
            endpoint=f"/api/import/smb/{kind}", token="test-import-token", full=full,
        )
    return run


async def test_more_than_100_files_resume_without_reopening_old_reports(
    run_job, smb_directory, db, monkeypatch, capsys,
):
    def write(day, value):
        stamp = date(2026, 1, 1) + timedelta(days=day)
        report_file(smb_directory, f"{SICK}{stamp}.csv", personnel("2025-12-31", value))

    for day in reversed(range(101)):
        write(day, 7 if day == 100 else 4)
    await run_job()
    assert (await db.scalar(select(Measurement))).value_num == 7
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert [event["filer"] for event in events if event["status"] == "hämtad"] == [100, 1]
    opened = []
    original = smbclient.open_file

    def track(path, **kw):
        opened.append(path)
        return original(path, **kw)

    monkeypatch.setattr(smbclient, "open_file", track)
    await run_job()
    assert not opened and "oforandrad" in capsys.readouterr().out
    write(101, 9)
    await run_job()
    assert len(opened) == 1
    assert (await db.scalar(select(Measurement))).value_num == 9
    # Tvingad omläsning för en filyta som bevarar storlek, mtime och filidentitet.
    opened.clear()
    await run_job(full=True)
    assert len(opened) == 102


async def test_byte_boundary_preserves_individual_cells_and_replays_older_correction(
    run_job, smb_directory, db, capsys,
):
    period = "2026-03-31"
    older = personnel(period, 4) + f"\n{period},23,SK.P.SJ.001,K12,8"
    newer = personnel(period, 6)
    report_file(smb_directory, SICK + "2026-04-04.csv", newer)
    report_file(smb_directory, SICK + "2026-04-02.csv", older)
    limit = len(older.encode())
    await run_job(limits=Limits(max_file_bytes=limit, max_total_bytes=limit))
    assert capsys.readouterr().out.count('"status": "hämtad"') == 2
    m = await db.scalar(select(Measurement))
    assert (m.value_num, m.details["serie"][0]["kvinnor"]) == (6, 8)
    report_file(smb_directory, SICK + "2026-04-02.csv", older[:-1] + "10")
    await run_job()
    await db.refresh(m)
    assert (m.value_num, m.details["serie"][0]["kvinnor"]) == (6, 10)


async def test_interruption_keeps_last_published_result_until_resume(
    run_job, smb_directory, db, monkeypatch, import_client,
):
    report_file(smb_directory, SICK + "2026-04-01.csv", personnel("2026-03-31", 4))
    await run_job()
    report_file(smb_directory, SICK + "2026-04-02.csv", personnel("2026-03-31", 7))
    report_file(smb_directory, SICK + "2026-04-03.csv", "fel format")
    report_file(smb_directory, SICK + "2026-04-04.csv", personnel("2026-03-31", 8))
    original = smbclient.open_file

    def interrupted(path, **kw):
        if path.endswith("04-04.csv"):
            raise ImportFailure("avbrott")
        return original(path, **kw)

    with monkeypatch.context() as m:
        m.setattr(smbclient, "open_file", interrupted)
        with pytest.raises(ImportFailure, match="avbrott"):
            await run_job(limits=Limits(max_files=1))
    pos = (await import_client.get("/api/import/smb/sjukfranvaro")).json()
    assert pos["antal"] == 3 and not pos["klar"]
    assert (await db.scalar(select(Measurement))).value_num == 4
    assert not (await db.scalar(select(SjukUnderlag))).aktuell
    await run_job()
    assert (await db.scalar(select(Measurement))).value_num == 8
    assert (await db.scalar(select(SjukUnderlag))).aktuell
    report_file(smb_directory, SICK + "2026-04-03.csv", personnel("2026-03-31", 9))
    await run_job()
    assert not (await db.scalar(select(SjukUnderlag))).aktuell
    assert (await db.scalar(select(Measurement))).value_num == 8


async def test_economy_prefers_regular_export_across_batches_and_later_runs(
    run_job, smb_directory, db,
):
    for day in (2, 9, 20):
        report_file(smb_directory, RR + f"2026-05-{day:02d}.csv", export(value=-day))
    await run_job("ekonomi", limits=Limits(max_files=1))
    report_file(smb_directory, RR + "2026-05-22.csv", export(value=-22))
    report_file(smb_directory, RR + "2026-06-02.csv", export("2026-05-31", -32))
    await run_job("ekonomi")
    m = await db.scalar(select(Measurement))
    assert [p["utfall"] for p in m.details["serie"]] == [-9, -32]
    assert m.details["period"] == "2026-05-31"


async def test_stale_job_cannot_publish_or_clear_another_jobs_position(import_client, db):
    path = "/api/import/smb/sjukfranvaro"
    first = {
        "start": 0, "revision": None, "fingeravtryck": "a" * 64, "sista": False,
        "filer": [{"namn": SICK + "2026-04-04.csv", "text": personnel("2026-03-31", 6)}],
    }
    saved = (await import_client.post(path, json=first)).json()
    assert saved["antal"] == 1 and not saved["klar"]
    assert (await import_client.post(path, json={**first, "sista": True})).status_code == 409
    repeat = {**first, "revision": saved["revision"], "start": 1, "sista": True}
    assert (await import_client.post(path, json=repeat)).status_code == 400
    assert (await import_client.get(path)).json()["revision"] == saved["revision"]
    assert await db.scalar(select(Measurement)) is None


async def test_rejected_last_batch_keeps_position_and_does_not_publish_partial_values(
    import_client, db,
):
    path = "/api/import/smb/sjukfranvaro"
    body = {
        "start": 0, "revision": None, "fingeravtryck": "a" * 64, "sista": True,
        "filer": [{"namn": SICK + "2026-04-04.csv",
                   "text": personnel("2026-03-31", 5) + "\n2026-03-31,999,SK.P.SJ.001,K20,6"}],
    }
    assert (await import_client.post(path, json=body)).status_code == 400
    assert (await import_client.get(path)).json()["antal"] == 0
    assert await db.scalar(select(Measurement)) is None

@pytest.mark.parametrize("lost_after", [1, 2])
async def test_lost_api_response_resumes_from_last_commit(
    run_job, smb_directory, db, monkeypatch, capsys, lost_after,
):
    for day in (1, 2):
        report_file(smb_directory, f"{SICK}2026-04-0{day}.csv", personnel("2026-03-31", day))
    request = smb_import.request_json

    def lose_response(endpoint, token, payload=None):
        response = request(endpoint, token, payload)
        if payload and response["antal"] == lost_after:
            raise ImportFailure("förlorat svar")
        return response

    with monkeypatch.context() as m:
        m.setattr(smb_import, "request_json", lose_response)
        with pytest.raises(ImportFailure, match="förlorat svar"):
            await run_job(limits=Limits(max_files=1))
    capsys.readouterr()
    await run_job()
    output = capsys.readouterr().out
    assert f'"redan_lasta": {lost_after}' in output
    assert output.count('"status": "hämtad"') == 2 - lost_after
    assert (await db.scalar(select(Measurement))).value_num == 2


async def test_new_control_file_does_not_republish_previous_values(
    run_job, smb_directory, db, capsys,
):
    report_file(smb_directory, SICK + "2026-04-01.csv", personnel("2026-03-31", 4))
    await run_job()
    capsys.readouterr()
    report_file(smb_directory, SICK + "2026-04-02.csv", "fel format")
    await run_job()
    result = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert result["status"] == "underlag_sparat_for_kontroll"
    assert result["uppdaterade"] == 0
    assert (await db.scalar(select(Measurement))).value_num == 4
