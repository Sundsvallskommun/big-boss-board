"""Delade textanteckningar genom dialogens HTTP-kontrakt."""

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.routers import anteckningar, dialogues
from app.seed import seed


@pytest.fixture
async def api(db: AsyncSession):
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


async def test_text_sparas_och_lases_utan_filmetadata(api):
    path = await block_url(api)
    response = await api.put(path, json={"text": "Följ upp målet"})
    assert response.status_code == 200
    block = response.json()
    assert set(block) == {"id", "kpi_area_id", "text", "uppdaterad_at"}
    assert (await dialog(api))["anteckningsblock"] == [block]


async def test_okant_kort_eller_verksamhet_skapar_inga_anteckningar(api):
    data = await dialog(api)
    org = data["organisation"]["id"]
    area = data["areas"][0]["area"]["id"]
    for org_id, area_id in [(0, area), (org, 0)]:
        path = f"/api/organisations/{org_id}/kort/{area_id}/anteckningsblock"
        assert (await api.put(path, json={"text": "Utkast"})).status_code == 404
    assert (await dialog(api))["anteckningsblock"] == []
