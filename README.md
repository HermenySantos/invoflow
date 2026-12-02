# Invoflow

Product name: **Invoflow**.

Upload a Portuguese receipt or invoice → IVA estimate → accountant pack.

This is a personal MIT product. It does not include Dorier / employer IP.

The public page at `/` is the v5 email waitlist (Portuguese by default, with an English toggle). Do not put a price, a pilot offer, or a second marketing design on it.

## One path: Docker Compose

Needs Docker Desktop or Engine + Compose.

```bash
git clone https://github.com/HermenySantos/invoflow.git
cd invoflow
docker compose up --build
```

Then open:

- App / landing: http://localhost:3000
- Upload (live demo): http://localhost:3000/upload
- API health: http://localhost:8000/health

Sign in with any email. Compose sets `MOCK_AUTH=1`, which is what turns mock auth on. No Azure, Clerk, or R2 keys.

Stop with `Ctrl+C`, then `docker compose down`.

## Path without Docker (pip + npm)

Needs Python 3.11+ and Node 18+. Tesseract is optional.

On Debian/Ubuntu, install the venv module first if `python3 -m venv` fails:

```bash
sudo apt-get install -y python3.12-venv python3-pip tesseract-ocr tesseract-ocr-por tesseract-ocr-eng poppler-utils
```

```bash
# API
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --port 8000
```

In another terminal:

```bash
cd frontend
npm install
npm run dev
```

`npm run dev` signs in without Clerk. Demo notes on the page need `NEXT_PUBLIC_DEMO_AUTH=1` and an empty Clerk key. `npm run build` fails unless `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` is set, or `NEXT_PUBLIC_DEMO_AUTH=1` is set on purpose.

Open http://localhost:3000

This path uses SQLite (`backend/invoflow.db`) and local files (`backend/mock_storage/`). If Tesseract or the `por` and `eng` packs are missing, OCR uses mock data and logs a warning that names `tesseract-ocr`, `tesseract-ocr-por`, and `tesseract-ocr-eng`.

Optional system OCR (Debian/Ubuntu):

```bash
sudo apt-get install -y tesseract-ocr tesseract-ocr-por tesseract-ocr-eng poppler-utils
```

Poetry is optional: `cd backend && poetry install && poetry run uvicorn app.main:app --reload --port 8000`.

## What is real vs mock

| Piece | Default | Paid optional |
| --- | --- | --- |
| Auth | Off unless `MOCK_AUTH=1` (Compose and `.env.example` set it) | Clerk |
| Storage | Local `mock_storage/` | Cloudflare R2 (+ boto3) |
| OCR | **Tesseract** if installed, else mock | Azure Document Intelligence |
| LLM polish | Off | Local Ollama (`OLLAMA_BASE_URL`) |
| Database | SQLite (no-Docker) or Compose Postgres | Neon / any Postgres |
| Export ZIP | Real (CSV + PDF + originals when on disk) | — |

IVA is an **estimate for review**, not a filing. Sales VAT is not entered in this version.

## Landing

`/` is the email waitlist. The form posts to `POST /api/waitlist`, which stores the address in Postgres. Signed-in routes (`/receipts`, `/summary`, `/upload`, `/scan`, `/settings`, `/sign-in`, `/sign-up`) are unchanged. The homepage does not show a price or a pilot offer.

`/privacy` is a stub. CVO: replace with real legal copy when hosting.

## OCR backends

`OCR_BACKEND=auto|tesseract|mock|azure`

- `auto` (default): Tesseract when the binary and the `por` and `eng` packs are present. Otherwise mock, with a warning in the log. `APP_ENV=production` refuses to start with `auto`.
- `tesseract`: open-source OCR + Portuguese field extractor (NIF, dates, IVA 6/13/23). Startup fails when the binary crashes, when either language pack is missing, or when a pack does not load.
- `mock`: demo vendors/amounts, no image reading. This choice does not log a fallback. `APP_ENV=production` refuses to start with `mock`.
- `azure`: optional paid Document Intelligence. Ignored unless endpoint + key are set.
- Any other value, including `tesseract-ocr`, is an error at startup. It is not treated as mock. `/health` reports `degraded`.

`pytest -m ocr_corpus` with `OCR_CORPUS=1` runs Tesseract over the synthetic fixtures and writes `docs/ocr-accuracy.md`. The score counts two unique text layouts and leaves out qpdf copies, QR-only cells, and empty cells. The default `pytest` run skips that suite. The `ocr-corpus` CI job regenerates the report and fails if it differs from the committed file.

Field extraction ideas (schema after OCR text) were adapted from the TaxHacker OSS pipeline. No proprietary blobs were copied.

## Project layout

```
invoflow/
├── backend/          FastAPI + SQLAlchemy
├── frontend/         Next.js 14 (landing + app)
└── docker-compose.yml
```

App routes: `/upload` (also `/scan`), `/receipts`, `/summary`.

## Tests

```bash
cd backend
source .venv/bin/activate
pytest
```

Verified in the cloud agent VM (no Docker on PATH): `pytest` 4 passed; API `/health` → `ocr_backend=tesseract`; Next `/` serves the Eggbot landing; upload of a PT receipt image extracted vendor, NIF, date, IVA 23%, and built a Q1 accountant ZIP (`summary.csv`, `summary.pdf`, original PNG).

## License

MIT
