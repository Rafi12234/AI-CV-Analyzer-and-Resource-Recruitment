# AI CV Analyzer & Resource Recruitment

A CV mapping and recruitment management module built with React, Python FastAPI, MySQL and Google Gemini. Create positions with configurable requirements and output fields, upload CVs in batches, review evidence and export position-wise candidate information to Excel.

[![CV module tests](https://github.com/Rafi12234/AI-CV-Analyzer-and-Resource-Recruitment/actions/workflows/ci.yml/badge.svg)](https://github.com/Rafi12234/AI-CV-Analyzer-and-Resource-Recruitment/actions/workflows/ci.yml)

## Tech stack

| Layer | Technology |
| --- | --- |
| Frontend | React 19, Vite, Lucide |
| Backend | Python 3.11/3.12, FastAPI, Uvicorn |
| Database | MySQL 8.0.16+ / 8.4, SQLAlchemy Core, PyMySQL |
| AI | Gemini API with persistent job scheduling and credential health checks |
| Document processing | PyMuPDF, python-docx, optional Tesseract OCR |
| Reports | openpyxl (Excel) |

## Quick start — existing installation (Windows)

Use this section if the database has already been verified and an owner account has been created. **Do not recreate the database, delete your virtual environment, reset your owner password, or run setup again for normal use.**

Open the project folder in VS Code and use PowerShell. Ensure the MySQL Server service is running.

**1. Update the code** (in the repository root):

~~~powershell
git pull origin main
~~~

**2. Configure Gemini:** open the existing backend/.env, add your own keys and check the model/project quota settings (see [configuration](#gemini-configuration)). Do not replace the file, because it contains your MySQL connection and application secret.

~~~powershell
notepad .\backend\.env
~~~

**3. Start the backend — terminal 1** (from the repository root):

~~~powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
~~~

You can also activate the environment with .\.venv\Scripts\Activate.ps1 and use python instead of the explicit executable. Activation is optional.

**4. Start the frontend — terminal 2** (open a separate terminal in the repository root):

~~~powershell
cd frontend
npm ci
npm run dev
~~~

Run npm ci only on the first installation or when the lockfile changes. npm install also works for normal development. Keep both terminals running. The development frontend proxies /api to FastAPI; no additional CORS or API URL configuration is required for the default ports.

**5. Open the application:** http://127.0.0.1:5173 and sign in using the owner email and password you chose during setup.

| Service | Address |
| --- | --- |
| React development UI | http://127.0.0.1:5173 |
| FastAPI documentation | http://127.0.0.1:8000/docs |
| API/database health check | http://127.0.0.1:8000/api/health |
| MySQL | 127.0.0.1:3306 |

A successful health check returns {"status":"ok"}; it does not prove that Gemini is reachable. Use the in-app settings to check the configured key count, then test with a synthetic CV.

## First-time installation (Windows)

### Prerequisites

- Git and a terminal (PowerShell / VS Code).
- Python 3.11 or 3.12, available as python.
- MySQL Server 8.0.16+ or 8.4, running locally. MySQL Workbench alone is not the database server.
- Node.js 20.19+ or 22.12+ and npm for local frontend development; not required when using the prebuilt frontend.
- A Google AI Studio project and Gemini API key(s) for CV analysis.

### Step 1 — clone and prepare MySQL

~~~powershell
git clone https://github.com/Rafi12234/AI-CV-Analyzer-and-Resource-Recruitment.git
cd AI-CV-Analyzer-and-Resource-Recruitment
~~~

If you have not already created the database, open database/CV_Mapping_Database_Setup.sql in MySQL Workbench and execute the entire script against your local server. The default database is cv_mapping_db. Do not reimport into an existing installation just to start the application.

### Step 2 — install and initialize the backend manually

~~~powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m app.setup_local
~~~

If a working virtual environment already exists, skip creating it. Setup creates backend/.env from the example if necessary, verifies the schema, configures the connection, generates APP_SECRET and creates the first owner account only when there is no existing owner.

| Prompt | What to enter |
| --- | --- |
| MySQL host | Press Enter for 127.0.0.1, or enter your actual server host |
| MySQL user | Your database username (root is the local default) |
| MySQL port | Press Enter for 3306, or enter your configured port |
| MySQL password | The existing MySQL account password; leave blank only if the account actually has no password or the correct password is already saved |
| Owner name | Your administrator's full name |
| Owner email | The email address you will use to sign in |
| Owner password | Choose a new application password (minimum 12 characters) |
| Confirm owner password | Enter exactly the same application password |

Password input is intentionally invisible in the terminal, even while typing. The owner password is independent of your MySQL password. There are no default application credentials; passwords are hashed, not stored as readable text. If an owner exists, setup preserves that account. It does **not** reset a forgotten password.

The success message is: "Database verified. Edit backend/.env and add GEMINI_API_KEY."

### Step 3 — configure Gemini and run

Edit the existing backend/.env as described below. Follow the two-terminal commands in [Quick start](#quick-start--existing-installation-windows) to start the frontend and backend. For a first install, do not run git pull unless you need to update.

### Alternative — automated setup

From the repository root, the optional setup script performs the backend steps above and installs/builds the React frontend:

~~~powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
~~~

Use it only for initial setup. To initialize just the backend, use the -BackendOnly option:

~~~powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1 -BackendOnly
~~~

For normal development, use the two-terminal approach instead.

## Gemini configuration

Modify **backend/.env**, not a frontend file. The following are example values, not live credentials or guaranteed quotas.

~~~dotenv
GEMINI_API_KEY=key1,key2,key3
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_PROJECT_ID=your-existing-google-project-id
GEMINI_RPM=5
GEMINI_TPM=60000
GEMINI_RPD=50
GEMINI_TIMEOUT_SECONDS=90
GEMINI_SERVICE_TIER=free_test
REAL_CV_PROCESSING_APPROVED=false
WORKER_ENABLED=true
~~~

- Replace the example keys with actual comma-separated keys from your authorized Google project. No line breaks or separate key variables are needed.
- Choose a model currently available to your project and enter the actual request/minute, tokens/minute and request/day limits shown in Google AI Studio. The template defaults are conservative examples, not provider guarantees.
- Keep keys in the same authorized project. Multiple keys do not multiply project quotas. The scheduler changes credentials after eligible failures, applies cooldowns and retries, and respects shared rate limits.
- Restart the backend after editing .env. Never commit actual credentials or paste secrets into support messages.

**Data protection:** free mode is intended for synthetic or truly anonymized, non-confidential test CVs. Real candidate data requires an appropriately approved paid service, privacy and retention review, and the explicit paid-processing settings mentioned below.

## Run the production build locally (single terminal)

If local frontend build tools are working:

~~~powershell
cd frontend
npm ci
npm run build
cd ..
powershell -ExecutionPolicy Bypass -File .\start.ps1
~~~

Open http://127.0.0.1:8000. FastAPI serves both the built frontend and API; do not start a separate Vite server when using this mode. This is local single-origin serving, not a fully hardened internet deployment.

### Windows Application Control / prebuilt frontend

If Windows blocks Rollup's native .node extension or another frontend build binary, npm may install successfully but Vite may fail. Reinstalling npm does not change the device's application-control policy. Keep security controls enabled; ask the device administrator for an approved installation if needed.

1. Pull the current main branch. On [GitHub Actions](https://github.com/Rafi12234/AI-CV-Analyzer-and-Resource-Recruitment/actions), open the successful **CV module tests** run matching your checked-out commit.
2. Sign in to GitHub and download the artifact named **cv-mapping-frontend** from that run.
3. Extract the ZIP contents directly into frontend/dist. Check that the paths are frontend/dist/index.html and frontend/dist/assets/, not an extra nested folder.
4. If the backend and owner were already set up, do not rerun setup. Otherwise perform backend-only setup as above.
5. In the repository root run the start.ps1 command from the previous section, then open http://127.0.0.1:8000.

The artifact contains only the tested static frontend, which avoids requiring Node.js or Rollup on the target PC. Builds are published for successful pushes to main and expire according to repository artifact retention. Backend native dependencies may still require administrator approval.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| "DLL load failed while importing _result_cy" | SQLAlchemy's optional compiled extension was blocked. See the supported pure-Python installation below. |
| "Application Control policy has blocked this file" mentioning Rollup | Use the matching prebuilt frontend or have the device administrator approve the required software. |
| "Database verified" followed by frontend build failure | Backend setup and owner creation already completed. Do not reset the database or repeat setup. |
| Invalid email or password | Use the exact owner email and application password selected during setup, not your MySQL credentials. Too many attempts temporarily rate-limit login. |
| Database connection refused / access denied | Ensure MySQL Server is running, confirm backend/.env host, port, username, password and DB_NAME. |
| APP_SECRET is missing | Run python -m app.setup_local from backend with its virtual environment Python. |
| Frontend not built on port 8000 | Use the Vite UI on port 5173, or build/extract frontend/dist for single-origin serving. |
| Port 5173 or 8000 already in use | Stop the old development process and restart using the documented ports; Vite uses a fixed backend proxy. |
| Gemini jobs wait, fail with 429, or time out | Verify project keys, model, actual quota, and network availability. Check job status and retry failed items when quota allows. |
| pip/npm update or funding notice | Informational; it does not mean setup failed. |
| Other native dependency DLL blocked | Do not disable device security. Consult the device administrator for an approved package/installation. |

To install SQLAlchemy without its optional compiled extensions (when its import is blocked), run these from the repository root:

~~~powershell
$env:DISABLE_SQLALCHEMY_CEXT = "1"
.\backend\.venv\Scripts\python.exe -m pip install --force-reinstall --no-cache-dir --no-binary=SQLAlchemy --no-deps "SQLAlchemy>=2.0.36,<2.2"
.\backend\.venv\Scripts\python.exe -c "import sqlalchemy; print(sqlalchemy.__version__)"
~~~

After verification, continue from the failed setup step. This uses SQLAlchemy's documented source-build option rather than turning off Windows security.

## Linux / macOS

Use the same SQL schema and .env settings. From the repository root:

~~~bash
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m app.setup_local
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
~~~

In another terminal at the repository root:

~~~bash
cd frontend
npm ci
npm run dev
~~~

Open http://127.0.0.1:5173. If using the single-origin build, run npm run build in frontend and open port 8000 instead.

## Project layout

~~~text
AI-CV-Analyzer-and-Resource-Recruitment/
  backend/
    app/          FastAPI routes, authentication, AI scheduler and worker
    tests/        Backend and MySQL integration tests
    .env.example  Configuration template
    requirements.txt
  database/
    CV_Mapping_Database_Setup.sql
  frontend/
    src/          React UI and API client
  .github/workflows/ci.yml
  setup.ps1
  start.ps1
~~~

## Workflow

1. **Positions**: create a job's requirements and custom output fields. The initial editable field suggestions include name, phone, email, education, experience and skills. Add or remove fields without changing the database schema. Editing a position publishes a new version.
2. **Upload CVs**: upload up to 500 PDF/DOCX files, give the batch an optional name, and start analysis. There is no position selection or classification dropdown. The backend automatically snapshots every active published position at batch creation, including catalogs with 50, 100, or more positions. Archived positions are excluded. The deployment mode controls data handling; free/test mode accepts only synthetic or fully anonymized non-confidential documents. The file hash prevents duplicate work within the batch.
3. **Processing & results**: the worker extracts CV text (optional Tesseract OCR for scans), evaluates the requirements of every snapshotted position in bounded request groups, and validates the structured outputs. After all comparisons are complete, the application recommends **at most one position per completed CV** when documented criteria support a unique best match. AI then fills only that position’s custom fields; ordinary name, email and phone columns are extracted locally. Unavailable values stay empty. Completed criterion and field groups are committed as checkpoints so quotas, retries or restarts do not repeat successful work. Comparisons are retained internally for review, not presented as mapped candidates.
4. **Review**: choose a position in the results filter to inspect mapped candidates, sorted by documented criterion count, not personal characteristics. This filter does not control analysis. All CVs, Unmatched CVs and Failed CVs are separate views. Owners/reviewers can open document-level comparison evidence, correct fields and explicitly confirm one position. No match or processing failure is not a hiring rejection.
5. **Excel**: download the selected position or entire batch with dynamic columns; each CV can appear in at most one position sheet. Include pending exports the AI recommendations too; without it only confirmed/corrected assignments appear. Full exports including pending data include All uploaded CVs, Unmatched CVs and Failed CVs sheets.

## Single-position matching rules

- All essential criteria must be documented. Preferred criteria are not mandatory; verified preferred evidence distinguishes multiple eligible positions.
- If no criteria are marked essential, all configured criteria are required for an automatic recommendation. New or edited positions must define at least one matching criterion. Existing positions with no criteria cannot be automatically matched. Job descriptions provide context; put mandatory qualifications and requirements into essential criteria.
- The unique candidate-to-position recommendation is based on required evidence plus preferred-criterion coverage and count. If two positions remain tied, leave the CV unmatched for review instead of forcing a choice.
- A confirmed/corrected owner/reviewer selection takes priority over the AI recommendation. Another position cannot be confirmed for the same CV in the same batch until the prior selection is removed. Removing the automatic match leaves the CV unmatched rather than silently assigning a different position. If a reviewer manually assigns an unmatched CV or changes its position, fields that were not automatically extracted for that position can be filled from the original CV in the review drawer.
- The existing candidate_mappings table retains position **assessment records** for audit, including unselected comparisons. The application computes the actual assignment from verified criteria and review status. No database migration, table reset, or destruction of existing batch history is needed. Previously analyzed batches are reclassified by the new assignment logic when viewed. Re-upload if you need fresh Gemini extraction with the new prompt.
- Unmatched means there is no uniquely supported position; failed CVs are not classified as unmatched. An owner should review uncertain or incomplete documentation instead of treating missing evidence as rejection.

## Data and scheduling

- SQLAlchemy Core + PyMySQL, pooled/pre-ping connections and parameterized queries, directly using your preinstalled SQL schema and views. Prisma Client Python is archived/unmaintained; SQLAlchemy is the maintained native Python alternative.
- Worker is started within FastAPI by default; browser closure does not interrupt jobs. Database leases and atomic commits prevent late/stale writes; unfinished jobs are recoverable after a backend restart. One active worker/request is the default. The number of positions is not capped; API request groups are bounded by item counts and configured token budget. A large catalog may require multiple calls per CV. Free-tier quota limits can make large batches take days or longer; selecting multiple keys from the same project does not increase the quota. The per-job attempt counter represents consecutive unsuccessful requests for the current checkpoint, while the API-attempt ledger preserves total requests. For a separate process, set `WORKER_ENABLED=false` in the API environment, run `python -m app.worker` separately.
- All configured keys share project quotas. Under lock the scheduler checks request/token estimates and daily usage, excludes disabled/cooling credentials, chooses eligible healthy keys by error/latency/idle time, and retries transient failures with backoff. HTTP 429 pauses the project; it never switches keys to evade quotas. Invalid credentials are disabled; exhausted jobs can be manually retried from the batch page. Missing keys cause jobs to wait. Restart after altering credentials. Actual rate availability and latency vary; no guarantee of zero delay.
- Free mode in this application is for fully synthetic or truly anonymized, non-confidential testing. The upload screen displays this mode and automatically records a test classification; it is the owner’s responsibility to supply only permitted documents. Do not upload identifiable real CVs or proprietary client data in free mode. API terms: https://ai.google.dev/gemini-api/terms. Rate limits: https://ai.google.dev/gemini-api/docs/rate-limits. For real CV processing, use an approved paid service, verify privacy/retention/consent, and then configure `GEMINI_SERVICE_TIER=paid_approved` and `REAL_CV_PROCESSING_APPROVED=true`. Contact details are extracted locally and redacted from AI requests when detected; local contact extraction is heuristic and reviewable.
- The original documents are kept in private `backend/storage`; MySQL holds metadata, extraction cache, job and mapping state. Use persistent storage and encrypted backups; archive or purge under an authorized retention workflow. Keep production database credentials least-privileged, enable TLS and secure cookies, restrict upload/request size at the reverse proxy, configure APP_ORIGINS, and add distributed login rate limiting. Local setup does not provide internet-facing production hardening by itself.
- For scanned PDFs, install Tesseract and its English traineddata. If the scan cannot be read, the file is marked failed rather than fabricating a result. Encrypted PDFs are not accepted. A CV or position configuration too large for configured limits fails safely; adjust actual quota settings or reduce the document.
- No API secrets, user password, real data, or example owner credentials are tracked in Git. Data-specific validation is necessary before deployment.

## Verification

From the repository root, run the backend unit tests with:
```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest -q
```
The test suite covers document parsing, structured evidence validation, credentials/cooldown selection, response error handling, field types, session tokens and Excel exports. The GitHub Actions workflow also imports the schema into a disposable MySQL 8.4 database, runs the opt-in integration tests with mocked Gemini (including 105 active positions, automatic inclusion, an interrupted/resumed analysis, winner-only extraction and Excel export), builds the React UI, and publishes the frontend artifact on successful main-branch pushes. To reproduce integration testing locally, use a disposable database named `cv_mapping_test_*`, set its connection environment variables, run `python tests/import_test_schema.py` from backend, and set `RUN_MYSQL_TESTS=1` before running pytest. Never run integration tests against an existing candidate database. Automated tests do not verify a live Gemini service or the target machine's application-control policy.

API docs: http://127.0.0.1:8000/docs. Health endpoint: /api/health.

## Examination module

The examination feature is independent of Gemini: question authoring, OTP access, timed responses, scoring, monitoring and exports run on FastAPI/MySQL/React. Existing CV Mapping remains unchanged.

### Add the examination tables to an existing database

In MySQL Workbench, open and execute **database/CV_Mapping_Examination_Setup.sql** against the existing `cv_mapping_db` database. The script creates six new tables with `IF NOT EXISTS` and does not drop, change or delete existing tables or rows. Run it once after the original CV schema (safe to repeat). For a custom database name, change the first USE statement. Back up your database before any schema work. No migration tool or setup rerun is required.

### Configure email OTP (backend/.env)

The existing owner login and Gemini settings remain unchanged. Add these settings (do not share or commit passwords):

~~~dotenv
EXAM_SMTP_HOST=smtp.gmail.com
EXAM_SMTP_PORT=465
EXAM_SMTP_USER=your-authorized-sender@gmail.com
EXAM_SMTP_APP_PASSWORD=your-google-app-password
EXAM_PUBLIC_URL=http://127.0.0.1:5173
EXAM_WORKER_ENABLED=true
~~~

Google App Passwords require 2-Step Verification and are not available for all account types; use an authorized sender account. The implementation uses SMTP over authenticated TLS; port 465 uses implicit TLS, other configured ports use STARTTLS. The backend generates hashed six-digit codes, expiry (10 minutes), a 60-second resend delay, five verification tries and persistent per-email/source limits. The app never exposes the OTP or SMTP password to the frontend. A request from an uninvited email receives the same generic response without sending a code. No dedicated OTP subscription is needed. For an organization-managed production email system use an approved transactional sender or OAuth-based email integration; Gmail SMTP is the implemented transport.

Use `npm install` and `npm run dev` after pulling because a new frontend dependency was added. The dev/build command copies the MediaPipe WASM runtime and downloads the pinned Face Landmarker model (SHA-256 verified) to locally served assets. Face data remains inside the candidate browser. If your Windows application-control policy blocks Vite, download and extract the matching CI-built `cv-mapping-frontend` artifact into `frontend/dist`; it includes the model/runtime assets, and FastAPI serves the frontend and API with `start.ps1`. In single-origin mode use `EXAM_PUBLIC_URL=http://127.0.0.1:8000`.

**Remote candidates:** Localhost URLs do not work from other devices. Deploy the app behind a public HTTPS origin, configure `EXAM_PUBLIC_URL`, append that exact origin to `APP_ORIGINS`, set `COOKIE_SECURE=true`, and restart. Use a trusted TLS deployment, protected SMTP credentials, access controls, monitored backups, data retention/deletion procedures, reverse-proxy request limits and an appropriate applicant consent/accommodation policy. Camera and microphone APIs require HTTPS or localhost. Do not email a localhost link to remote candidates.

### Owner workflow

1. Open **Examinations → New examination**, select an existing active position and provide the title, instructions, exam start and close date/time, duration and monitoring setting. Dates are shown in the user's local timezone and stored in UTC.
2. Build questions: yes/no, single choice, multiple selection, dropdown, short text, descriptive, scale, numeric, date, time, single-choice grid and checkbox grid. Add optional PNG/JPEG images (512 KB each), marks, required flags and answer keys. Descriptive and questions without keys support manual scoring. File-upload questions are not provided in this version.
3. Save a draft, then publish. Publication snapshots the latest completed, uniquely assigned position matches with valid candidate email addresses across batches. Ambiguous shared emails are excluded rather than merging identities; missing/duplicate email counts are shown. Published questions cannot be edited to protect exam integrity.
4. Copy the private URL or use **Gmail draft**. BCC is the default to protect recipient privacy; optionally select To after the privacy warning. For large recipient sets, drafts are grouped by 35 recipients. Review and send yourself; the app does not send bulk invitations silently.
5. Candidates verify their registered email, explicitly consent, complete camera/microphone, face calibration and fullscreen checks, then start. The backend starts and enforces the deadline (the earlier of duration and exam closing time). Answers are incrementally saved; reconnecting with the same authorized session resumes only the remaining time. Deadlines are swept by a background thread even without the candidate's browser, and are checked on each API call. A candidate can withdraw/end an attempt without pretending to complete the exam.
6. Review results, objective marks, manually grade responses, inspect recorded events and select a review outcome. Export the results, individual answers and event summary as Excel sheets. Owners can close an examination early.

### Proctoring limitations and privacy

MediaPipe Face Landmarker 0.10.21 and its pinned model run locally in the candidate's browser. No webcam frames or audio are recorded or uploaded. Gaze is an approximate calibrated iris/head-position signal, not proof of cheating; lighting, glasses, camera placement and accessibility needs can affect it. The app requires a supported desktop browser and device permission for proctored exams; owners may create a non-proctored examination for accommodations. Microphone permission/track interruptions are monitored, not conversations or speech content.

Fullscreen, tab visibility, camera/microphone interruption and navigation signals are recorded when available. Browsers cannot physically lock a user's computer or prevent leaving. Correlated technical events within a short window count once; after the fourth distinct technical rule event, the attempt is ended and marked **review required**. Gaze and face alerts are advisory only, not automatic disqualification. The owner must review circumstances before recording a disqualification. Browser telemetry can be interrupted or tampered with, and is not a substitute for a secure testing environment or human oversight.

The integration tests use a disposable MySQL instance, synthetic candidates, a mocked SMTP sender, and simulated monitoring events. Validate actual Gmail sending, candidate-device permissions, camera calibration and network conditions before real recruitment use. The previous Gemini scheduler remains configured per active project; different-project keys must not be treated as interchangeable quota multipliers for one workload.

