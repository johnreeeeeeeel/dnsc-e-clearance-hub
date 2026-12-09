# Deploying the DNSC e-Clearance Hub on HelioHost

A repeatable guide for putting the Flask + SQLite API and the HTML/CSS/JS frontend on HelioHost (Plesk, WSGI). It reflects the setup that worked: domain `dnsceclearance.heliohost.us`.

> **Never paste real keys or passwords into chat, Git or documents.** Use placeholders like `<new value>` everywhere in the repo.

---

## 0. How it works

| Part | On HelioHost |
|---|---|
| Flask API + SQLite | Runs through WSGI (`hub/flask.wsgi`) |
| Frontend (HTML/CSS/JS) | Plain static files in the web root |
| Mock Registrar (`:8001`) | **Not hosted.** Sync locally, then upload the finished `hub.db` |
| `python app.py`, `http.server 5500` | Not used online |

**Important facts learned the hard way**

1. The **web root is the domain folder itself**: `dnsceclearance.heliohost.us/`. The `httpdocs/` folder inside it is *not* the web root. Anything inside the domain folder is public unless blocked.
2. Reading works but saving fails if SQLite cannot write: the `dnsc-hub/` folder **and** `hub.db` must be writable.
3. HelioHost WSGI caches Python code for up to about 2 hours, so backend edits may not show immediately.
4. A 404 that shows an Apache "Not Found" page means the request never reached Flask. A JSON 404 means Flask received it.

---

## 1. Final folder layout

Everything stays inside the domain folder:

```
dnsceclearance.heliohost.us/              <- WEB ROOT (https://dnsceclearance.heliohost.us/)
├── dnsc-hub/                             <- PRIVATE (blocked by its own .htaccess)
│   ├── .htaccess                         <- denies all web access
│   ├── backend/
│   │   ├── app.py
│   │   ├── config.py
│   │   ├── db.py
│   │   └── ... (the other .py files)
│   ├── vendor/                           <- qrcode package (for the slip QR)
│   ├── hub.db
│   └── .env
├── hub/                                  <- API entry
│   ├── .htaccess
│   └── flask.wsgi
├── index.html  student.html  staff.html  admin.html
├── css/     style.css  index.css  student.css  staff.css
├── js/      api.js  student.js  staff.js  admin.js  scanner.js  sidebar.js
└── assets/images/   (logos, background, favicon)
```

Do **not** keep an `httpdocs/` folder with project files inside the domain folder.

---

## 2. Part A: Prepare on your PC

### A1. Create new secrets

Run each command as many times as needed:

```powershell
python -c "import secrets; print(secrets.token_hex(16))"      # HUB_SECRET_KEY, HUB_HMAC_KEY (different values)
python -c "import secrets; print(secrets.token_urlsafe(12))"  # each demo password
```

Put them in your **local** `.env` (keep the same variable names, `seed_users.py` reads them):

```ini
REGISTRAR_API_URL=http://127.0.0.1:8001/api/v1
DATABASE_PATH=hub.db

REGISTRAR_API_KEY=<new value>
HUB_HMAC_KEY=<new value>
HUB_SECRET_KEY=<different new value, 16+ characters>
STARTER_HMAC_KEY=it312-starter-demo-key-change-me

# PASSWORDS FOR DEMO
ADMIN_PASSWORD=<new>
REGISTRAR_PASSWORD=<new>
LIBRARIAN_PASSWORD=<new>
CASHIER_PASSWORD=<new>
OSA_PASSWORD=<new>
STUDENT_PASSWORD=<new>
```

### A2. Start the mock Registrar (Terminal 1, leave it running)

Use the same key as `REGISTRAR_API_KEY` in `.env`:

```powershell
cd C:\xampp\htdocs\dnsc-e-clearance-hub\mock_registrar
$env:REGISTRAR_API_KEY="<same value as in .env>"
python registrar_mock_api.py
```

Wait until it says it is listening. Check `http://127.0.0.1:8001/api/v1/students` in a browser: a 401 or JSON means it is up.

### A3. Build the database (Terminal 2)

```powershell
cd C:\xampp\htdocs\dnsc-e-clearance-hub
venv\Scripts\activate
del hub.db
python backend\registrar_client.py
python scripts\seed_users.py
```

`registrar_client.py` should print something like `{'received': 40, 'saved': 40, ...}`.

If it says *"Cannot reach Registrar ... actively refused"*, the mock is not running. Start Terminal 1 first.

### A4. Fill the holiday cache

HelioHost may block outgoing requests, so cache the holidays now:

```powershell
python -c "import sys; sys.path.insert(0,'backend'); import db,holidays; print(holidays.deadline_info(db.get_conn()))"
```

It must show `"holidays_checked": true`.

### A5. Bundle the QR library

Needed for the student slip (`/me/slip`):

```powershell
pip install qrcode --target vendor
```

A relative path avoids CORS and http/https problems.

### A7. Clean the repo

- No real keys or passwords in `how_to_run_the_project.md`; use placeholders.
- `.gitignore` lists: `.env`, `hub.db`, `vendor/`, `logs/`, `archive/`, `quarantine/`.
- Check Git history: `git log -p -- how_to_run_the_project.md`. If old secrets were committed, rotate them (done in A1).

---

## 3. Part B: Upload to HelioHost

Use Plesk **File Manager**. Enable "show hidden files" so `.htaccess` is visible.

### B1. Create `dnsc-hub/` and upload

Inside `dnsceclearance.heliohost.us/`, create `dnsc-hub/` and upload:

```
dnsc-hub/
├── backend/        <- whole folder, keep its name, no __pycache__
├── vendor/
├── hub.db
├── .htaccess
└── .env            <- create on the server (B2)
```

Do not upload `venv/`, `mock_registrar/`, `logs/`, `archive/`, or your local `.env`.

### B2. Create `dnsc-hub/.env` on the server

```ini
DATABASE_PATH=hub.db
HUB_SECRET_KEY=<same as local, 16+ characters>
HUB_HMAC_KEY=<same as local>
STARTER_HMAC_KEY=it312-starter-demo-key-change-me
CORS_ORIGINS=https://dnsceclearance.heliohost.us
```

No Registrar settings and no demo passwords are needed on the server.

### B3. Block web access to `dnsc-hub/`

Create `dnsc-hub/.htaccess`:

```apache
Options -Indexes
<IfModule mod_authz_core.c>
    Require all denied
</IfModule>
<IfModule !mod_authz_core.c>
    Order deny,allow
    Deny from all
</IfModule>
```

**Check** that these show 403 or Not Found (never a download or a listing):

- `https://dnsceclearance.heliohost.us/dnsc-hub/hub.db`
- `https://dnsceclearance.heliohost.us/dnsc-hub/backend/app.py`
- `https://dnsceclearance.heliohost.us/dnsc-hub/.env`

### B4. Set write permissions (needed for saving holds and sign-offs)

SQLite writes `hub.db` and a journal file in the same folder.

| Item | Permission |
|---|---|
| `dnsc-hub/` folder | `rwx rwx r-x` (775) |
| `dnsc-hub/hub.db` | `rw- rw- r--` (664) |

If it still fails, test with 777 and 666, then tighten again later.

### B5. Create the API entry in `hub/`

`hub/.htaccess`:

```apache
Options +ExecCGI
RewriteEngine On
RewriteBase /
RewriteRule ^(flask\.wsgi/.*)$ - [L]
RewriteRule ^(.*)$ hub/flask.wsgi/$1 [QSA,PT,L]
```

If you get a 403 on `flask.wsgi`, add this line at the end:

```apache
AddHandler cgi-script .py
```

`hub/flask.wsgi`:

```python
import os, sys, importlib, traceback
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", "dnsc-hub"))
VEND = os.path.join(ROOT, "vendor")
sys.path.insert(0, VEND)
sys.path.insert(0, os.path.join(ROOT, "backend"))

# Forget any stale import listing of the vendor folder
sys.path_importer_cache.pop(VEND, None)
importlib.invalidate_caches()
```

This finds `dnsc-hub` beside `hub`, so no absolute path is needed.

### B6. Test the API

Open: `https://dnsceclearance.heliohost.us/hub/api/v1/health`

Expected: `{"status":"ok"}`

If it shows Apache's "Not Found", try `https://dnsceclearance.heliohost.us/hub/flask.wsgi/api/v1/health`. If only that one works, the `.htaccess` in `hub/` is not applied (check its name, folder and contents).

### B7. Upload the frontend

Copy the **contents** of `frontend/` (not the folder itself) into `dnsceclearance.heliohost.us/` so `index.html` sits directly in the domain folder, next to `hub/` and `dnsc-hub/`. Keep `css/`, `js/` and `assets/images/` exactly as they are.

### B8. Fix the frontend API address

In `frontend/js/api.js`, line 2:

```js
const API = "/hub/api/v1";
```

### B8. Final check

Open `https://dnsceclearance.heliohost.us/` and test:

- [ ] Login as a student with the **new** password
- [ ] Status, offices and deadline appear
- [ ] Login as staff: put an office on hold, then clear it
- [ ] Student slip shows a QR code
- [ ] Admin: audit log shows the actions, report downloads
- [ ] Hard refresh (Ctrl+Shift+R) after any JS change

---

## 4. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Apache "Not Found" page at `/hub/api/v1/health` | `hub/` is not directly in the domain folder, or `.htaccess` missing or hidden | Move `hub/` into the domain folder; check the `.htaccess` content |
| 403 on `flask.wsgi` | Handler not allowed | Add `AddHandler cgi-script .py` |
| 500 error right away | `HUB_SECRET_KEY` missing or under 16 characters, `.env` missing, wrong layout | Check `dnsc-hub/.env`; read the error log in Plesk |
| "Cannot reach the server" at login | `js/api.js` still has `127.0.0.1:5000` or an old cached file | Set `const API = "/hub/api/v1"`; Ctrl+Shift+R; clear site data |
| "Request failed (404)" at login | Wrong URL prefix (for example doubled `/api/v1`) | Final URL must be `/hub/api/v1/auth/login` |
| Login says invalid credentials | `hub.db` built with different passwords than you are typing | Rebuild locally with the current `.env`, upload `hub.db` again |
| "Something went wrong" when saving a hold or sign-off | SQLite cannot write | Fix permissions (B4) |
| Slip says QR codes unavailable | `vendor/qrcode` missing | Re-run A5 and upload `vendor/` |
| Deadline says holidays could not be checked | Holiday cache empty and outgoing requests blocked | Re-run A4, upload `hub.db` again |
| Works, then fails on refresh, or old code still showing | WSGI caching (up to about 2 hours) | Wait, or request WSGI Control Access on the HelioNet forum |
| Old design or old URL after editing JS | Service worker or browser cache | F12 → Application → Service Workers → Unregister; Clear site data |

**Reading the real error:** the API hides details by design. Open the error log in Plesk (Logs) and look for `Unhandled error` or `sqlite3.OperationalError`.

---

## 5. Updating the site later

| Change | What to do |
|---|---|
| Frontend (HTML/CSS/JS) | Upload the changed files, then Ctrl+Shift+R |
| Backend Python files | Upload to `dnsc-hub/backend/`, then edit and save `hub/flask.wsgi` (add a space). The reload may take up to about 2 hours without WSGI Control Access |
| New students or users | Rebuild `hub.db` locally (A2 and A3), then re-upload it. This replaces the **live** data, including audit entries made online |
| Change passwords or keys | Update local `.env`, rebuild `hub.db`, update the server `.env`, upload both |

Back up the server `hub.db` (download it) before replacing it.

---

## 6. Security checklist

- [ ] `dnsc-hub/` is blocked from the web (B3 checks pass)
- [ ] No real secrets in Git, chat or documents
- [ ] `HUB_SECRET_KEY` and `HUB_HMAC_KEY` are different, random, 16+ characters
- [ ] New demo passwords given to raters, old ones retired
- [ ] SSL is on (the site opens with `https://`)
- [ ] Permissions are no wider than needed (775 / 664 if that works)

---

## 7. Not covered here

- `process_drop_folder.py` and `daily_hold_summary.py` need SSH or Plesk scheduled tasks. Keep copies of the original starter files in a separate test-data folder before running the drop-folder script on real files.
- Hosting the mock Registrar online is not needed, because the sync happens locally before upload.
