# Arkitektur — Big Boss Board (bbb)

Teknisk översikt för utvecklare. För att komma igång, se [`../README.md`](../README.md).
För konventioner (visuellt språk, svenskt UI, dataregel), se [`../AGENTS.md`](../AGENTS.md).

## Innehåll

- [Systemöversikt](#systemöversikt)
- [Tjänster & nätverk](#tjänster--nätverk)
- [Request-flöde (en domän)](#request-flöde-en-domän)
- [Datamodell](#datamodell)
- [Nyckeltal: importerade vs dialog-only](#nyckeltal-importerade-vs-dialog-only)
- [Datainflöden](#datainflöden)
- [Migrationer & seed](#migrationer--seed)
- [Visuellt token-lager](#visuellt-token-lager)
- [Viktiga designbeslut & fallgropar](#viktiga-designbeslut--fallgropar)
- [Miljövariabler](#miljövariabler)
- [Tester](#tester)

## Systemöversikt

Kommunens drift använder OpenShift-anpassade containrar, SAML och Redis. Se
[OpenShift-planen](OPENSHIFT_PROD_PLAN.md) och [SAML-kontraktet](SAML_SSO_PLAN.md).
Nedanstående nätverksbild visar den separata Compose/Dokploy-körvägen med tre tjänster. Endast **frontend** är publik; den proxar
`/api/*` vidare till backend, så allt ligger på en domän (inga CORS-bekymmer).

```
                 Internet (HTTPS)
                      │
              ┌───────▼────────┐
              │ Traefik (TLS)  │  ← Dokploy sätter domän + Let's Encrypt
              └───────┬────────┘
                      │  :3000
        ┌─────────────▼──────────────┐
        │ frontend (Next.js, SSR)    │
        │  · sidor = server components│
        │  · /api/* → rewrite ────────┼──────┐  internt nät (bbb-internal)
        └─────────────┬──────────────┘      │
       SSR-fetch      │ (BACKEND_INTERNAL_URL)│
                      ▼                        ▼
              ┌────────────────┐        ┌────────────┐
              │ backend        │        │ db         │
              │ (FastAPI/:8000)│───────▶│ Postgres16 │
              └────────────────┘        └────────────┘
              endast /api, OpenAPI       namngiven volym
              på /api/docs               (ej publik)
```

Backend och db har **inga publicerade portar** — de nås bara på det interna
compose-nätverket `bbb-internal`.

## Tjänster & nätverk

Definierade i [`../docker-compose.yml`](../docker-compose.yml):

| Tjänst | Image/Build | Exponerar | Anteckning |
| --- | --- | --- | --- |
| `db` | `postgres:16-alpine` | `5432` (internt) | Namngiven volym `db-data`. |
| `backend` | `./backend` (Python 3.12-slim) | `8000` (internt) | `entrypoint.sh`: migrate → gunicorn (uvicorn-workers). |
| `frontend` | `./frontend` (Node 22 **bookworm-slim**) | `3000` (internt; publik via Traefik) | Next standalone. Healthcheck är node-baserad. |

Lokalt lägger [`../docker-compose.override.yml`](../docker-compose.override.yml) till en
host-port för `frontend` (`FRONTEND_PORT`). Dokploy använder **enbart** `docker-compose.yml`.

## Request-flöde (en domän)

- **Sidladdning:** webbläsaren → Traefik → frontend. Sidorna är Server Components med
  `export const dynamic = "force-dynamic"` och hämtar data **server-side** direkt mot
  backend på det interna nätet (`BACKEND_INTERNAL_URL`, default `http://backend:8000`).
- **Klient-anrop:** webbläsarens `fetch("/api/…")` går till frontend, som via
  `next.config` **rewrites** proxar `/api/*` → backend. Samma domän → inga CORS.
- **Access-gate:** `frontend/middleware.ts` kontrollerar SAML-sessionen via `/api/me`
  i kommunens `AUTH_MODE=saml`. Åtkomstkakor används endast i `access_code`-läget. `/api/import/*` och `/api/admin/*` **undantas** —
  backend gatar dem själv (`auth/admin_access.py`: import-token **eller** inloggad
  admin-session, kontrollerat före kroppen läses). `/brand` (loggan) är också undantagen (publik).
- **Robusthet:** `frontend/lib/api.ts` (`fetchJson`) har timeout + retry på server-fetchar;
  varje route har `loading.tsx`/`error.tsx`. Se [fallgropar](#viktiga-designbeslut--fallgropar).
- **Tokenkontroll före kropp:** import- och adminroutrarna använder `ImportTokenRoute`
  i `app/auth/import_token.py`. Samma ägare validerar tokenen innan FastAPI läser JSON;
  OpenAPI beskriver Bearer-auth. Inget separat proxyfilter tar bort SAML-cookies.
- **Kodsession:** `lib/access-session.ts` signerar roll, nonce och 8 timmars giltighet
  med `SESSION_SECRET`. Den delade koden skickas aldrig som cookie. Samma verifiering
  används av middleware och adminvyer; kod-/nyckelrotation ogiltigförklarar sessionerna.
  SAML:s sessionsägare, cookie och `SECRET_KEY` är separata.
- **Loginspärr:** tio försök per klient och kvart, reserverade före asynkront arbete.
  IP hämtas ur betrodd sista `X-Forwarded-For`; IPv6 grupperas per /64. Räknarna är
  minnesbegränsade och lokala per frontend-process. För access_code över flera repliker
  behövs även gemensam begränsning i ingressen; SAML:s backendspärr är oförändrad.
- **Headers:** Next sätter CSP för inbäddning, objekt och bas-URL samt nosniff,
  referrer-/permissions-policy och HSTS. CSP begränsar inte formulärens externa
  omdirigeringar, eftersom IdP-adressen konfigureras först vid containerstart.

## Datamodell

SQLAlchemy-modeller i [`../backend/app/models.py`](../backend/app/models.py). Tabeller:

```
organisation ──1:*── dialogue ──1:*── measurement ──*:1── kpi_area ──*:1── support_function
   (förvaltning)        │                (mätdata,          │  (nyckeltal)     │  ──1:*── tool
person (ansvarig_chef) ─┘                 unik/dialog+area)  ├──1:*── question
                        ├──1:*── activity ───────────────────┤  (dialogfrågor)
                        └──1:*── area_status ────────────────┘
                                 (manuell status, append-only historik/dialog+area)

Fristående:
  submission                 — inkorg/intake (fri text från projektdeltagare)
  status_fraga, statusrapport — innehåll till status-sidan (/status)
```

- **`dialogue`** = en uppföljning för en **förvaltning** (`organisation`) med en
  `ansvarig_chef` (`person`) och en `period`.
- **`measurement`** = utfall för ett nyckeltal i en dialog (unik per `dialogue`+`kpi_area`).
  Har `status` (good/warn/alert eller null när underlag saknas), värde/mål, trend och en fri `details`-JSON (t.ex. HME-serie,
  ekonomins månadsserie/resultaträkning, sjukfrånvarons köns-/ålders-nedbrytning).
- **`area_status`** = manuellt satt status + kommentar för nyckeltal **utan** mätdata.
  **Append-only historik** — varje sparning är en ny rad; senaste raden gäller.
- **`kpi_area`** har `questions` (dialogfrågor) och en `support_function` (stödfunktion).

## Nyckeltal: importerade vs dialog-only

Två sorters nyckeltal, som renderas olika i frontend:

| Typ | Nyckeltal | Data | Kort i UI |
| --- | --- | --- | --- |
| **Importerade** | `ekonomi`, `hme`, `sjukfranvaro` | `measurement` (via import) | Värde, mätare, trend, diagram (`DetailPanel`) |
| **Dialog-only** | `verksamhet`, `digital`, `kommunikativt` | inga mätvärden — dialogfrågor + `area_status` | Frågeställningar + manuellt satt status/kommentar med historik (`QuestionPanel`) |

`GET /api/dialogues/{id}` returnerar **alla** områden; `measurement = null` för dialog-only.
Nyinitierade dialoger saknar mätvärden. Befintliga mätvärden rensas aldrig vid uppstart
eller initiering. Manuell status sätts i dialogflödet: `POST /api/dialogues/{id}/areas/{area_id}/status` (append).

Bakgrund/roadmap för dialog-only-nyckeltalen finns i [`BYGGPLAN.md`](BYGGPLAN.md) §16–17.

## Anteckningar i dialogen

`anteckningsblock` har en unik rad per verksamhet och nyckeltalsområde.
Alla som har åtkomst till dialogen delar anteckningarna, även över flera
dialogtillfällen. Endast öppen information får förekomma. Aktiviteter och
manuell status behåller sina egna flöden per dialog.

- `GET /api/dialogues/{id}` hämtar verksamhetens anteckningar tillsammans med korten.
- `PUT /api/organisations/{organisation_id}/kort/{area_id}/anteckningsblock`
  sparar hela texten, högst 200 000 tecken. Den som sparar senast skriver över
  tidigare text. Det finns ingen versionshistorik. `AnteckningsblockDock`
  behåller utkast vid kortbyte och skickar en sparning åt gången per kort i fliken.

Anteckningarna lagras i PostgreSQL och ingår i den ordinarie databasbackupen.
Se [drift och återställning](DEPLOY.md#införa-anteckningar).

Den kompakta kortraden och de stora korten använder samma statusberäkning.
Sjukfrånvarodiagrammet visar de senaste tolv kalendermånaderna räknat från
senaste stängning. Luckor i serien lämnas kvar och importen bevarar historiken.

## Datainflöden

**Organisationerna är master** (BYGGPLAN §18): förvaltningslistan bor i
[`../backend/app/seed_data/organisationer.json`](../backend/app/seed_data/organisationer.json)
(`orgId` = `organisation.kod`) som mall för uttrycklig initiering av en tom databas.
Därefter äger databasen organisationerna. Nyckeltalen nedan **kopplar** mot dessa via
koden — de skapar aldrig förvaltningar. Malländringar påverkar inte befintliga rader;
organisationsändringar i drift kräver en separat granskad datamigrering.

Riktig data (HME, ekonomi, sjukfrånvaro) **versionshanteras aldrig** och matas in via
admin-skyddade endpoints: `IMPORT_TOKEN` (skript/automation) **eller** inloggad
admin-session (`/api/docs` i webbläsaren, inkorgen). Alla är
**idempotenta upsertar** — säkra att köra om. Skripten i [`../scripts/`](../scripts/)
använder enbart Python-stdlib.

| Nyckeltal | Endpoint(s) | Skript | Källformat |
| --- | --- | --- | --- |
| HME | `POST /api/import/hme-rapport` (rapport + valfria delindex), `/hme` (normaliserat) | `import_hme.py` | JSON (officiell rapport) |
| Ekonomi | `POST /api/import/ekonomi-filer` (API/CLI), `/ekonomi`, `/ekonomi-csv`, `/ekonomi-serie` | `import_ekonomi.py`, `import_ekonomi_serie.py` | Qlik-CSV (månadsserie ur flera dagsuttag) |
| Sjukfrånvaro | `POST /api/import/sjukfranvaro-filer` (API/CLI), `/sjukfranvaro-csv` | `import_sjukfranvaro.py` | Qlik personal-CSV (senaste uttag per period) |

```bash
# Exempel (kör mot lokal instans eller prod):
IMPORT_TOKEN=… python3 scripts/import_ekonomi_serie.py --url http://localhost:3000
IMPORT_TOKEN=… python3 scripts/import_sjukfranvaro.py --dir sjukfranvaro-indata --url http://localhost:3000
```

Nyckeln kopplas till rätt förvaltning via masterdata-koden (`organisation.kod` ↔ CSV:ns
`Enhet`). Backend äger normalisering och urval; skripten transporterar underlaget.

**Schemalagd filhämtning:** `python -m app.smb_import --kind ekonomi|sjukfranvaro`
körs som separata CronJobs med backendens image. `app/report_import.py` äger den
gemensamma filtransporten för jobben och de två manuella filimportskripten;
`app/smb_import.py` äger SMB-anslutning och körning. Inga importregler dubbleras i
jobbet. Filurvalet skiljer `kpidata_RR_förvaltning_YYYY-MM-DD.csv` från
`kpidata_Personal_förvaltning_YYYY-MM-DD.csv` direkt på `\\saas066.personal.sundsvall.se\Kommun`;
originalfilnamnen bevaras. Ekonomi-CSV måste innehålla nettokostnadsmåttet för att inte fel rapporttyp
ska behandlas som ekonomidata. Drift, gränser och aktivering finns i
[DEPLOY.md](DEPLOY.md#schemalagd-rapportimport-från-smb).

SMB-jobbet läser positionen med `GET /api/import/smb/{typ}` och skickar
sorterade omgångar med `POST` till samma adress (`ekonomi` eller `sjukfranvaro`).
Båda använder importens ordinarie behörighetskontroll. `app/smb_contract.py`
delar filnamnsmönster och svarskontrakt mellan jobb och API. En rad per typ i
`smb_import` håller revision, antal, sista namn, fingeravtryck av filmetadata,
slutmarkering och normaliserat urval. Jobbet får bara positionen och räknare.
`services/smb_import.py` låser KPI-raden per omgång och avvisar en föråldrad
revision med HTTP 409, även vid samtidig förstagångsimport.

`EkonomiUrval` och `SjukUrval` används också av de manuella flerfilsimporterna.
Endast sista omgången publicerar mätvärden och aktuella varningar tillsammans
med positionen. Efter avbrott kan jobbet fortsätta från sparat urval. Ändringar
bland tidigare lästa filer leder till omräkning från början.

- **Ekonomi:** prognos minus helårsbudget för nettokostnad `SK.EK.RR.005`, i mnkr.
  `services/ekonomi.py` äger bedömningen vid både import och läsning. Negativ diff är
  underskott. Noll eller saknad budget/prognos ger ingen bedömning. Filurvalet prioriterar
  senaste uttag dag 1–9 månaden efter rapportperioden, annars senaste tillgängliga uttag.
  Fil- och enkelperiodimport uppdaterar angivna månader och bevarar övrig historik samt
  senaste huvudvärde. `/ekonomi-serie` är en uttrycklig ersättning av serien.
  Varje förvaltnings senaste tillgängliga period används, även om den saknas i sista filen.
  En tidsbegränsad aprilrättning för kod 24 fyller endast saknad prognos vid den dokumenterade
  budgeten; ett faktiskt källvärde har företräde. Regeln och beslutskällan finns i `ekonomi.py`.
- **Sjukfrånvaro:** R12, grön ≤6 %, gul >6–7,5 %, röd >7,5 % eller ökning >1,5
  procentenheter på exakt tre månader. Gammalt aggregat blandas inte med R12 och visas
  neutralt tills nytt underlag importerats. CSV-formatets personalmått `SK.P.AM.` används
  som formatmarkör; kontrollera mot dataägaren att produktionsuttaget faktiskt avser R12.
  Importerat personalantal används i kostnadsschablonen; saknat antal ger ingen
  kostnadsberäkning. Noll anställda är ett giltigt värde. Uppskattningen är
  antal × R12-procent × 3 000 kr per år, inte bokförd kostnad eller säker besparing.
- **HME:** total och delperspektiv har egna årsserier. Import av enbart totalen bevarar
  befintliga perspektiv; en explicit tom perspektivkarta i `/hme` rensar dem. Årsangivelsen
  på varje perspektivkort visar om underlaget är äldre än totalens. Helt undertryckta
  enheter hoppas över och räknas i importresultatet.
- **Importvalidering:** felaktiga datum, ogiltiga/icke-ändliga tal och andelar utanför
  0–100 får inte påverka mätvärden. Sjukfrånvarons flerfilsimport bevarar sådana
  filer separat för kontroll; övriga importvägar avvisar dem före skrivning. Filer kan skickas som CSV/TXT med BOM. Webbens och
  flerfils-API:ts gräns är 100 filer och 15 MB totalt.
- **Organisationer och frågor:** mastern skiljer förvaltning från bolag/förbund.
  `dialogbaserad` anger vilka nyckeltal som följs upp med egna frågor; dessa ersätter
  områdets allmänna frågor för just organisationen. Övriga frågor påverkas inte.
  `rubrik` etiketterar frågan, `bygger_pa` anger enkätursprung.
- **Statusrapporter:** `aterstaende` lagrar återstående aktiviteter, separat från `punkter`.
  Befintligt publicerings-API äger både fälten.

### API-åtkomst i kommunens drift

OpenShift exponerar frontend på `https://chefdialog.sundsvall.se`. Frontend proxar
`/api/*` till backend. Backend och PostgreSQL behöver inga egna publika portar.
Importerna tar `Content-Type: application/json` och accepterar **en av två** behörigheter,
kontrollerade av backend före läsning av kroppen (`auth/admin_access.py`):

- `Authorization: Bearer <IMPORT_TOKEN>` — skript, curl, integrationer. Finns headern
  avgör den ensam. Fel token ger 401; tom `IMPORT_TOKEN` på servern ger 503.
- **Inloggad admin-session** (`bbb_session`, roll `admin` via `SAML_ADMIN_GROUPS`) — utan
  header. Vanlig `user` ger 403, utloggad 401.

Appen har ingen importvy eller server action för filuppladdning. I stället fungerar
API-dokumentationen på `/api/docs` (schema `/api/openapi.json`) som gränssnitt: den
följer den vanliga inloggningen, och sessionskakan följer med anropen på samma domän,
så en inloggad admin kan köra importerna därifrån **utan token**. Swagger visar båda
vägarna (`HTTPBearer` och `AdminSession`). Import-API:erna kan även anropas direkt från
egna integrationer:

| POST-väg | JSON-kropp |
| --- | --- |
| `/api/import/hme-rapport` | `{ "rapport": { ... }, "delindex": { ... } }` (delindex är valfritt) |
| `/api/import/ekonomi-filer` | `{ "filer": [{ "namn": "originalfilnamn.csv", "text": "CSV-innehåll" }] }` |
| `/api/import/sjukfranvaro-filer` | Samma `filer`-format med Qliks R12-underlag |

Bevara ekonomifilernas ursprungliga namn; backend använder uttagsdatumet i namnet för
att välja ordinarie uttag. Enklast används de befintliga skripten, som packar filerna
åt anroparen. Med `IMPORT_TOKEN` satt i miljön, kör från repots rot:

```sh
python3 scripts/import_hme.py --url https://chefdialog.sundsvall.se --file /sokvag/HME_totalindex.json
python3 scripts/import_ekonomi_serie.py --url https://chefdialog.sundsvall.se --dir /sokvag/ekonomi
python3 scripts/import_sjukfranvaro.py --url https://chefdialog.sundsvall.se --dir /sokvag/sjukfranvaro
```

Kör från en dator eller server som når appdomänen över HTTPS och litar på dess
certifikat. Det krävs ingen direkt databasanslutning från datorn som kör importen.
Status-sidans admin-inkorg hämtas server-side via `lib/admin-api.ts adminAuthHeaders()`:
i saml-läget vidarebefordras admin-sessionen, så frontend behöver `IMPORT_TOKEN` **bara i
access_code-läget** (där backend saknar sessioner). Importer från CLI använder backendens token.

**Status-sidan** (`/status`) har egna vägar: en publik inkorg (`POST /api/submissions`,
gatas av access-koden) och admin-skyddad triage/publicering (`/api/admin/...`, samma
behörighet som importen).

## Migrationer & seed

`backend/entrypoint.sh` kör vid **varje** start:

1. `alembic upgrade head` — migrationer i [`../backend/alembic/versions/`](../backend/alembic/versions/) (kedjad revisionshistorik).
2. Gunicorn — startas endast om migrationerna lyckas.

`python -m app.seed` är ett **separat engångskommando**, före första användning av en ny
installation. Kommandot kontrollerar samtliga apptabeller. Finns någon rad avslutas det
utan ändringar, även om andra tabeller är tomma. Alembics revisionstabell ingår inte i
kontrollen. En enda transaktion skapar referensdata, organisationer, dialoger och initialt
statusinnehåll; fel rullar tillbaka hela initieringen. Inga mätvärden skapas och inga
rapportfiler läses. Kör initieringen en gång utan samtidig användartrafik.

Efter initiering äger databasen innehållet. Importer sker via API/CLI och befintliga
importtjänster. Ändringar i organisationer, frågor och övrig referensdata behöver en
uttrycklig, granskad datamigrering; att redigera seed-mallar ändrar bara nya installationer.
Statuskort och rapporter kan redigeras via sina admin-API:er. Seed återställer aldrig
borttaget innehåll och används inte för reparation av en delvis fylld databas.

Ny migration: lägg en fil i [`../backend/alembic/versions/`](../backend/alembic/versions/) —
kopiera formatet från en befintlig och kedja `down_revision` till nuvarande head. Källkoden är
**inte** bind-mountad (den byggs in i imagen via `COPY`), så migrationen byggs in vid
`docker compose build backend` och körs vid start. Enum-typen `status` (good/warn/alert) finns
redan i DB:n — referera den med `create_type=False` i nya tabeller (se `8b3c4d5e6f07_area_status.py`).

## Visuellt token-lager

Frontend hämtar Sundsvalls **visuella grundintryck** men implementerar det i ett **eget,
litet token-lager** — `@sk-web-gui` används inte. Tailwind 4-tokens och CSS-bas bor i en fil:

- `frontend/app/globals.css` — `@theme` för färger, spacing (`--spacing: 1px`), radie och typografi, samt CSS-bas och komponentklasser.

Markupen använder token-utilities (`bg-background-content`, `text-dark-secondary`,
`vattjom-surface-primary`, status-tokens via `components/status.ts`). **Skriv aldrig ny hex
i sid-markup** — använd en token-utility, lägg värdet i globals.css om det saknas. Lokala
UI-primitiver finns i `frontend/components/ui/`. Fullständiga regler i [`../AGENTS.md`](../AGENTS.md).

## Viktiga designbeslut & fallgropar

Sådant som inte syns i koden men är lätt att gå på:

- **Backendens XML-bibliotek byggs från källa i två installationssteg.** Dockerfilen
  installerar först `lxml` med versionen från `requirements.lock`, sedan resten med
  `--no-binary=xmlsec`. Då kan xmlsec:s isolerade byggmiljö hämta lxml:s headers från
  en wheel utan att källkompilera en extra lxml-version. Runtime-lxml och xmlsec
  länkas fortfarande mot systemets libxml2; `pip check` och import av SAML-biblioteken
  verifieras i bygget. Låsfilen äger alla runtime-versioner. Projektmetadata och
  appkod kopieras efter beroendeinstallationen så att de kan ändras utan att bygga
  om XML-biblioteken. Byggmiljön måste behålla Dockerlagren för att cachen ska återanvändas.

- **Frontend-basimage måste vara glibc** (`node:22-bookworm-slim`), **inte** Alpine/musl.
  musl:s parallella DNS-uppslag träffar en conntrack-race i Docker → intermittenta ~5 s
  DNS-stopp när SSR slår upp `backend` (symptom: sidan hänger, noll CPU, gateway timeout).
  glibc har inte problemet. Konsekvens: slim-imagen saknar `wget`/`curl` → **healthchecken
  är node-baserad** i compose.
- **Diagram (recharts) laddas `ssr: false`** (`next/dynamic` i `DetailPanel`). recharts är
  tungt att server-rendera och ger inget på servern; att SSR:a dem mättade den resurs-
  begränsade frontend-processen under samtidig last.
- **`force-dynamic`-sidor har `loading.tsx` + `error.tsx`**, och server-fetcharna i
  `lib/api.ts` har timeout + retry. Utan det kan en trög/hängande backend frysa en mjuk
  navigering utan återkoppling.
- **Endast migrationer körs vid varje backend-start; seed körs separat för tom databas.** En trasig migration blockerar starten
  (och därmed Traefik-routingen). Testa lokalt först.
- **En domän + proxy.** Lägg aldrig till CORS/host-portar på interna tjänster; låt frontend
  proxa `/api/*`.

## Miljövariabler

Alla dokumenterade i [`../.env.example`](../.env.example). Riktiga värden ligger i Dokploy,
aldrig i repo.

| Variabel | Tjänst | Beskrivning |
| --- | --- | --- |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | db | Postgres-uppgifter. |
| `DATABASE_URL` | backend | `postgresql+asyncpg://…@db:5432/…` (måste matcha ovan). |
| `IMPORT_TOKEN` | backend (+ frontend endast i access_code) | Maskinnyckel för `/api/import/*` och `/api/admin/*`. Tom = tokenvägen avstängd; inloggad admin-session (saml) fungerar ändå. |
| `BACKEND_INTERNAL_URL` | frontend | Intern backend-URL för SSR/rewrites (default `http://backend:8000`). |
| `ACCESS_CODE` | frontend + backend | Åtkomstkod. Tom kod kräver `ALLOW_OPEN_ACCESS=true`, annars fail-closed. |
| `SESSION_SECRET` | frontend | Minst 32 tecken för signerade kodsessioner. Krävs när koder används, även lokalt; samma värde på alla frontend-repliker. Används inte av SAML. |
| `ALLOW_OPEN_ACCESS` | frontend | Explicit lokal/demo-flagga för öppen access. Ska aldrig vara `true` i drift. |
| `ADMIN_ACCESSCODE` | frontend | Admin-kod som dessutom visar inkorgen på `/status`. |
| `NODE_ENV` / `PORT` | frontend | Standard `production` / `3000`. |
| `FRONTEND_PORT` | (lokalt) | Host-port i override-filen. Används inte i Dokploy. |

## Tester

Riktade backendtester finns i `backend/tests/` (pytest, pytest-asyncio, httpx och
SQLite i minnet för produktkontrakt). Frontendens `tests/` innehåller Node-prov av
API-transport, komponentmarkup, tema och middleware. SQLite-proven ersätter
inte migrationsprov med PostgreSQL; markupprov ersätter inte webbläsargranskning.

Dev-verktyg installeras lokalt via backendens `.[dev]` och frontendens `npm ci`.
Typkontroll: `frontend/node_modules/.bin/tsc --noEmit --incremental false -p frontend/tsconfig.json`.
Riktade prov från reporoten:

```sh
backend/.venv/bin/python -m pytest backend/tests/test_ekonomi_import.py backend/tests/test_product_imports.py backend/tests/test_anteckningar.py -q
node --experimental-transform-types --test --test-concurrency=1 frontend/tests/product.test.mjs
node --test --test-concurrency=1 frontend/tests/anteckningar.test.cjs frontend/tests/review.test.cjs frontend/tests/middleware.test.cjs frontend/tests/theme.test.mjs
```

På utvecklings-Macen körs varje test, typkontroll, installation och bygge genom den
globala resurssupervisorn enligt arbetsmiljöns instruktioner. Fullständiga byggen,
serverstarter och webbläsartester körs endast efter uttrycklig begäran.


### Sjukfrånvaro: ofullständiga och obekräftade underlag

`services/sjukfranvaro_import.py` äger både normaliseringen och klassificeringen.
`POST /api/import/sjukfranvaro-filer` behandlar varje fil separat:

- R12-format: ett personalmått i **Mått-kolumnen** (`SK.P.AM.`) är fortfarande
  formatindikatorn. Detta är ingen verifiering av Qliks beräkningsmetod; den behöver
  bekräftas av dataägaren. Saknade deluppgifter lagras som null. Även ett saknat
  totalvärde tillåts när andra sjukfrånvarouppgifter finns; då uteblir status och trend.
- Tolkbart innehåll utan denna indikator: `matmetod_okand`. Normaliserade värden visas
  separat under ”Underlag att kontrollera”, aldrig som R12 eller i dess beräkningar.
- Felaktigt innehåll: `ogiltigt_underlag`. Originalet bevaras men inga värden används.
  Andra giltiga filer i samma anrop kan fortfarande importeras.

Tabellen `sjuk_underlag` äger kontrollfilerna: originaltext, filnamn, SHA-256,
ankomsttid, klassificering och en validerad förhandsvisning. Filnamn normaliseras till
NFC. Samma namn + innehåll sparas en gång; ändrat innehåll bevaras som en ny version.
Senaste mottagna versionen är aktuell. En rättad R12-fil med samma namn släcker den
äldre varningen utan att radera originalet. Filer som försvinner från källmappen
raderas inte automatiskt ur arkivet. Upprepad hämtning av samma filer är idempotent.
Detta är ett arkiv för kontrollunderlag, inte versionshistorik för alla R12-mätvärden.

Vid manuell flerfilsimport skrivs arkiv och R12 i samma transaktion. SMB-jobbet
kan spara nya arkivposter som inaktiva mellan omgångarna och aktiverar dem
tillsammans med R12-uppdateringen. Endast förväntade format- och
värdefel klassificeras; databas- och programfel ska fortfarande stoppa importen.
`skapade`, `uppdaterade` och `hoppade_over` avser förvaltningar. `filer_importerade`
avser filer som skickats till R12-importen, `filer_for_kontroll` filer som bevarats
separat och `underlag_sparade` nya arkivposter (0 vid oförändrad omkörning).
Även ett paket med enbart kontrollfiler returnerar HTTP 200, med 0 R12-filer.

Dialogens `sjuk_kontroll` visar högst 50 aktuella kontrollfiler för förvaltningen,
med `fler_finns` vid fler träffar. Originaltext och andra förvaltningars värden ingår
inte i läs-API:t. Otolkbara filer saknar säker organisationskoppling och visas som
filvarningar i sjukfrånvarovyn för alla förvaltningar. Originaltext laddas bara vid
uttrycklig databasgranskning; åtkomst och backup följer databasens befintliga skydd.
Ingen rådata versionshanteras i Git. Varningarna innebär inte ett automatiskt
beslut om vilken äldre mätmetod som använts.

Den direkta JSON-importen och enfils-CSV-importen behåller kravet på R12. CLI och
CronJob använder samma regler för klassificering av flera filer.
