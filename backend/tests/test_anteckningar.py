"""Anteckningar och bilagor genom dialogens HTTP-kontrakt."""

from pathlib import Path

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.routers import anteckningar, dialogues
from app.seed import seed
from app.services import filer

BINAR = {"Content-Type": "application/octet-stream"}


@pytest.fixture
async def api(db: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FILER_DIR", str(tmp_path))
    await seed(db)
    app = FastAPI()
    app.include_router(anteckningar.router)
    app.include_router(dialogues.router)

    async def session():
        async with AsyncSession(db.bind, expire_on_commit=False) as fresh:
            yield fresh

    app.dependency_overrides[get_session] = session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def dialog(api: AsyncClient, index: int = 0):
    dialogs = (await api.get("/api/dialogues")).json()
    response = await api.get(f"/api/dialogues/{dialogs[index]['id']}")
    response.raise_for_status()
    return response.json()


async def block_url(api: AsyncClient, kort: int = 0) -> str:
    data = await dialog(api)
    org = data["organisation"]["id"]
    area = data["areas"][kort]["area"]["id"]
    return f"/api/organisations/{org}/kort/{area}/anteckningsblock"


async def test_per_organisation_och_kort(api):
    first = await block_url(api)
    second = await block_url(api, 1)
    assert (await dialog(api))["anteckningsblock"] == []
    for path, text in [(first, "Utkast"), (second, "Underlag"), (first, "Rad 1\nRad 2")]:
        result = await api.put(path, json={"text": text})
        assert result.status_code == 200 and result.json()["uppdaterad_at"]
    blocks = (await dialog(api))["anteckningsblock"]
    assert sorted(b["text"] for b in blocks) == ["Rad 1\nRad 2", "Underlag"]
    assert (await dialog(api, 1))["anteckningsblock"] == []
    assert (await api.put(first, json={"text": "a" * 200_001})).status_code == 422
    assert (await api.put(first, json={"text": ""})).json()["text"] == ""


async def test_bilaga_fore_text_och_borttagning(api, tmp_path):
    path = await block_url(api)
    posted = await api.post(
        f"{path}/filer", params={"filnamn": "../rapport.txt"}, content=b"Rapport", headers=BINAR
    )
    assert posted.status_code == 201
    info = posted.json()
    assert info["filnamn"] == "rapport.txt" and "lagringsnamn" not in info
    saved = await api.put(path, json={"text": "Granska rapporten"})
    assert saved.json()["filer"] == [info]
    assert (await dialog(api))["anteckningsblock"] == [saved.json()]
    link = f"/api/filer/{info['id']}"
    response = await api.get(link)
    assert response.content == b"Rapport"
    assert response.headers["content-disposition"].startswith("attachment")
    assert (await api.delete(link)).status_code == 204
    assert (await api.get(link)).status_code == 404
    assert list(tmp_path.iterdir()) == []
    (block,) = (await dialog(api))["anteckningsblock"]
    assert block["filer"] == [] and block["text"] == "Granska rapporten"


async def test_avvisad_fil_lamnar_varken_fil_eller_block(api, tmp_path, monkeypatch):
    path = await block_url(api)
    monkeypatch.setattr(filer, "MAX_FIL_BYTES", 4)

    async def chunks():
        yield b"123"
        yield b"45"

    for name, body, status in [
        ("fil.exe", b"x", 422),
        ("tom.csv", b"", 422),
        ("stor.pdf", b"12345", 413),
        ("strom.txt", chunks(), 413),
    ]:
        response = await api.post(f"{path}/filer?filnamn={name}", content=body, headers=BINAR)
        assert response.status_code == status
    missing = "/api/organisations/0/kort/0/anteckningsblock/filer?filnamn=test.txt"
    assert (await api.post(missing, content=b"x", headers=BINAR)).status_code == 404
    assert list(tmp_path.iterdir()) == []
    assert (await dialog(api))["anteckningsblock"] == []


async def test_utan_volym_fungerar_text_men_inte_uppladdning(api, monkeypatch):
    monkeypatch.setenv("FILER_DIR", "")
    assert (await dialog(api))["filregler"] is None
    path = await block_url(api)
    assert (await api.put(path, json={"text": "Sparas"})).status_code == 200
    upload = await api.post(f"{path}/filer?filnamn=test.txt", content=b"x", headers=BINAR)
    assert upload.status_code == 503
