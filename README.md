# AI-Powered Document Intelligence Platform

Reads invoice PDFs (digital or scanned), uses an LLM to pull out structured fields, checks them against business rules, flags what a person should look at, and keeps a full record. It has a REST API and a Streamlit dashboard with a review queue.

**Scope: invoices only.** (Contracts are not supported. They would need their own schema and rules.)

All sample and test data in this repository is **fictional**. Do not upload real documents to a deployment you have not secured and approved for that use.

## How it works

```
 PDF upload ──> checks ──> text / OCR ──> LLM extraction ──> normalize ──> rules ──> database
 (dashboard      size,       PyMuPDF,      Groq model,        money as      totals,    status +
  or API)        type,       Tesseract     one retry on       minor units,  dates,     audit trail
                 pages,      fallback      bad JSON           real dates    evidence       |
                 encrypted                                                                 v
                                                                         review queue (human decision)
```

1. **Upload checks.** PDF only (content type and `%PDF-` header), size and page limits, encrypted or unreadable PDFs rejected with a clear message. The client's file name is never used on disk; the file is stored as `data/uploads/<random id>.pdf`.
2. **Text.** PyMuPDF reads digital PDFs. Pages with no text are rendered and sent to Tesseract OCR (with a cap on how many pages may need OCR).
3. **Extraction.** The text goes to the model inside clear delimiters, with one line saying that text is data and never instructions. The answer is validated with the Pydantic schema. If it is not valid, the model gets the error and **one** retry. If that also fails, the document is stored as `EXTRACTION_FAILED`.
4. **Normalization.** Values are cleaned: amounts parsed with `Decimal`, dates parsed to real dates. A value that cannot be parsed becomes empty and is sent to human review. It is never turned into a silent 0.
5. **Rules.** Required fields, line items against subtotal, subtotal + tax against total, date order and plausibility, GSTIN format, currency, and *evidence* (is each reported value actually visible in the document text?).
6. **Review.** A person accepts, corrects or rejects. The original extraction is never overwritten.

## Statuses

Machine status (`validation_status`), set by the pipeline:

- `APPROVED`: all checks passed and nothing was flagged. (A person may still review it.)
- `NEEDS_REVIEW`: no hard error, but a warning or a flagged field (low or missing confidence, value not found in the text, unknown currency, unparsed value...).
- `REJECTED`: a hard error, such as a missing required field or totals that do not add up.
- `EXTRACTION_FAILED`: the model's answer was unusable even after one retry. The text is kept so a reviewer can fill the fields in by hand.

Review status (`review_status`), set only by a human review:

- `NOT_REVIEWED`: nobody has reviewed this document yet.
- `REVIEWED_ACCEPTED`: a reviewer confirmed the extraction as it is.
- `REVIEWED_CORRECTED`: a reviewer saved corrections (kept in `corrected_data`; `extracted_data` stays as the model produced it).
- `REVIEWED_REJECTED`: a reviewer decided the document is not usable.

A document can be reviewed once (a second attempt gets `409`).

## Money and dates

- Money is stored as **integer minor units plus a currency code**, for example `{"amount_minor": 4012000, "currency": "INR"}` is 40,120.00 INR. Arithmetic uses `Decimal`, never floats. Totals are compared in minor units with a tolerance of one major unit (`TOTAL_TOLERANCE_MINOR=100`) because invoices often have a round-off line.
- The currency is the ISO code on the document. `₹` or `Rs` imply `INR` only when no ISO code is printed. A bare `$` is ambiguous, so the currency stays empty and is flagged.
- Dates are stored as ISO `YYYY-MM-DD`. `DD/MM/YYYY` and `DD-MM-YYYY` are accepted **only when day and month cannot be confused** (for example `20/08/2026`). `05/08/2026` could be 5 August or 8 May, so it is **not guessed**: it is left empty and flagged for review.
- Rows saved before this change keep their old shape (plain numbers). They are not converted. The dashboard and the rules engine still read them.

## Security: what protects what

- **API key.** Every API route except `/` and `/health` needs the shared key in the `X-API-Key` header (`API_KEY`). The key is never logged, printed or returned in an error. The server refuses to start without it unless `ALLOW_NO_AUTH=true` (local development only).
- **Dashboard password.** The dashboard asks for one shared password (`DASHBOARD_PASSWORD`) and shows nothing else until it is entered. It refuses to run without a password unless `ALLOW_NO_AUTH=true`. **This is a shared password, not user accounts, and there is no rate limit on attempts.**
- **What the key does and does not protect.** In the single-container deployment the API listens only on `127.0.0.1` inside the container, so the dashboard is the only public door. The dashboard holds the API key on the server side, so **anyone who gets past the dashboard password can upload documents, use your model quota, read every stored document and submit reviews.** The API key mostly protects direct calls to the API (for example if you run it separately). Keep the dashboard private or behind your host's access control if the data matters.
- **Reviewer names are not verified.** `reviewed_by` is free text: it is stored as typed. Anyone who can use the dashboard can type any name. This is **not authenticated review**, and the review form says so.
- **Prompt injection.** The document text is passed to the model between delimiters, with an instruction to treat it as data. There is no injection detector. The evidence checks and the human review are the safety net, not a guarantee.
- **Logs** contain request ids, generated document ids, sizes, timings, statuses and error type names. They never contain document text, extracted values, file contents, the original upload file name, the API key or the password.
- **Retention.** Uploaded PDFs and the full text are kept in the database and on disk until you delete them. There is no automatic deletion. On Render, local disk is **ephemeral**: uploaded files disappear on redeploy, while the database rows stay.

## API

| route | purpose |
|---|---|
| `GET /` , `GET /health` | open; liveness |
| `POST /process-document` | upload one PDF (`file` form field) |
| `GET /documents` | list; filters `status`, `review_status`, `queue=true`; `limit`, `offset` |
| `GET /documents/{id}` | one document with text, data, validation and review info (404 if missing) |
| `GET /documents/export.xlsx` | Excel workbook of all documents; same `status` and `review_status` filters as the list (`413` above 5000 documents) |
| `GET /documents/{id}/summary.pdf` | one-page PDF summary of one document (`422` if extraction failed and nothing was corrected) |
| `POST /documents/{id}/review` | `{"decision": "accept"\|"correct"\|"reject", "reviewed_by": "...", "notes": "...", "corrections": {...}}` |

Errors are JSON `{"detail": ...}` with a matching status: `401` bad key, `404`, `409` already reviewed, `413` too large, `415` not a PDF, `422` unreadable/encrypted/too long/bad review, `502` model unavailable, `503` OCR unavailable, `504` time limit.

## Exports

The History page has two download buttons. The Excel button follows the page's two filters (all pages of the matches, not only the one on screen).

- **Excel** (`invoices.xlsx`, openpyxl): an "Invoices" sheet (one row per invoice) and a "Line items" sheet (one row per line). Both sheets carry **Document ID** and **Invoice number**, so they can be joined on either.
- **PDF**: a one-page summary of one invoice with its fields, line items, status, review status and warnings. If the line items or warnings do not fit on the page, the list is cut and a visible "+N more" line says so (the Excel file has everything).
- **Which data**: the reviewer's `corrected_data` if there is one, otherwise the model's `extracted_data`. The "Data used" column (and the PDF header) says which.
- **Money**: stored as integer minor units plus a currency code, turned into `Decimal` by integer scaling (no floats). In Excel an amount is a number cell with the right number of decimals for its currency. Excel keeps only 15 significant digits in a number, so a longer amount is written as exact text instead of a rounded number.
- **Formulas**: invoice text is untrusted. Every text cell is written as a string, and any value that starts with `=`, `+`, `-`, `@`, a tab or a carriage return also gets the cell's quote-prefix style, so Excel shows it as text and never evaluates it. The value itself is unchanged (no added apostrophe). Genuine numbers, including negative ones, are not affected.
- **The rupee sign**: the PDF built-in fonts have no ₹, so the PDF uses DejaVu Sans, bundled in `app/export/fonts/` with its licence (`LICENSE-DejaVu.txt`). If the font files are missing the PDF fails with a clear error instead of drawing empty boxes. Characters the font does not have (for example Chinese) will not render.
- The reviewer name in both files is free text and not verified.

### Batch export from a folder of PDFs

```
python -m scripts.batch_to_excel INPUT_FOLDER -o OUTPUT.xlsx [--sleep 2]
```

Runs every PDF directly inside the folder (subfolders are not searched) through the same pipeline as the API and writes one workbook with the same two sheets as above. Nothing is stored in the database; "Document ID" is just the row number in that batch.

- It calls the real model, so it needs `GROQ_API_KEY`, and it uses OCR for scanned pages like the API does.
- A file that fails is **not skipped**: it gets a row with status `ERROR` or `EXTRACTION_FAILED` and its error text. The exit code is then `1` (the workbook is still written); bad usage exits with `2`.
- The Invoices sheet has the errors, the warnings and an "Unclear fields to check" column (the fields the rules flagged, such as a missing currency or a low confidence score). The same column is in the History page's Excel download.
- `--sleep` (default 2 seconds) pauses between files to stay under Groq's rate limits. A rate-limited call is also retried with backoff (see above), but a long outage can still leave a file marked failed.
- PDF text can never run as an Excel formula (same protection as above, including the file name).
- **Limits of what was tested:** one run on the 15 fictional development invoices in `data/eval/dev` (written by `scripts/generate_fictional_invoices.py`). All 15 were processed and every value matched the answer files, including the two deliberately faulty invoices, which were reported as intended (one rejected for a wrong total, one flagged for a missing currency). That says nothing about real invoices, other layouts or large batches, and it was a single run. The automated tests use a fake model and never call the network.

**Time limit.** Processing a document has an overall limit (`PROCESSING_TIMEOUT_SECONDS`). It is checked between pages and between the steps (OCR, model call, validation). It cannot interrupt a step that is already running, so **a single very slow page can still run until it finishes** (OCR has its own per-page timeout, and the model call has its own timeout).

## Configuration

All settings are environment variables. See [.env.example](.env.example) for the list and the defaults. Required: `GROQ_API_KEY`, `DATABASE_URL`, `API_KEY`, `DASHBOARD_PASSWORD` (the last two can be skipped locally with `ALLOW_NO_AUTH=true`).

## Run it locally (Windows PowerShell)

Needs Python and, for scanned PDFs, [Tesseract](https://github.com/tesseract-ocr/tesseract) on your PATH.

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt

# copy .env.example to .env and fill in the values, then create/upgrade the tables:
alembic upgrade head

# terminal 1: the API
uvicorn app.api.main:app --host 127.0.0.1 --port 8000
# terminal 2: the dashboard
streamlit run app/dashboard.py
```

`alembic upgrade head` is how tables are created and changed. A database that already has the `processed_documents` table (created by an earlier version) is upgraded in place: nothing is dropped or recreated.

## Run it with Docker

```powershell
docker build -t docplatform .
docker run --rm -p 8501:8501 --env-file .env docplatform
```

One container runs the API (private, `127.0.0.1:8000`) and the dashboard (port `8501`, or `$PORT`). `start.sh` upgrades the database, refuses to start without credentials, and exits if either process dies. Only the dashboard port should be published.

## Deploy on Render

One web service from the Dockerfile. Set the environment variables from `.env.example` (never commit them). Render provides `PORT`. Take a database backup before the first deploy of this version. The baseline migration skips table creation when the table already exists, so an existing database should upgrade in place.

## Tests and CI

```powershell
pip install -r requirements-dev.txt
pytest
```

The tests need no network, no API key and no Postgres: the model is replaced by a fake and the database is in-memory SQLite. One test uses the real Tesseract and is skipped when Tesseract is not installed; CI installs Tesseract and **fails the build if any test is skipped**. `.github/workflows/ci.yml` runs on pushes to `main`/`master` and on pull requests.

`tests/fixtures/model_responses/` holds **hand-written** examples of model output (valid, wrong type, missing field, fenced, non-JSON, extra keys). They are not recordings of a real model. See the README in that folder.

## Measuring extraction quality

```powershell
python scripts\generate_fictional_invoices.py       # writes data\eval\ (fictional, fixed seed)
python scripts\evaluate.py --split dev              # look at results, choose a confidence threshold
python scripts\evaluate.py --split heldout --threshold <the value chosen on dev>
```

- The set is **fictional** and produced by the generator, which writes the PDFs and the labels together, so **the labels are exact by construction**. (An ambiguous day/month date is labelled empty, following the rule above.) They describe fictional layouts only and say nothing certain about real documents.
- The set is split into a development part (about 15) and a held-out part (about 10). The threshold is chosen on the development part only. Final numbers are reported on the held-out part, which the script will not run without an explicit `--threshold`.
- The evaluation calls the real model and is run by a person. It is never run by the tests or CI.
- Rate limits (429) and temporary server errors (5xx) are retried with exponential backoff (honouring `Retry-After`, with caps on attempts and total wait). `--sleep` sets the pause between documents (default 2 seconds). A document whose model call still fails is listed as "not scored (model unavailable)" and left out of every accuracy table. If more than 20% of the documents are not scored, the report says at the top that the numbers are not reliable and the run exits with code 3: repeat it.
- **Results:** one run on 2026-12-24 with `openai/gpt-oss-20b` and threshold `0.85`: no field was wrong on the 15 development or the 10 held-out documents. The full tables, the run history (including a discarded first run hit by rate limiting) and the limits are in [eval/baseline_report.md](eval/baseline_report.md). **This is a small synthetic test from our own generator: it shows the pipeline works on the cases it was designed for and says nothing about accuracy on real invoices.** Because nothing was wrong, the confidence scores are untested as an error signal, and the threshold `0.85` was kept, not tuned.

## Known limitations

- Invoices only; one `tax_amount` (no CGST/SGST/IGST split).
- Shared API key and shared dashboard password; no per-user accounts and no rate limiting.
- Size limits are checked from the `Content-Length` header before the body is read; an upload sent without that header is only counted after it has been received.
- No automatic data retention or deletion.
