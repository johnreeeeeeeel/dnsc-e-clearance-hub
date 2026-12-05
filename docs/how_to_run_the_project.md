# HOW TO RUN THE PROJECT

## 1. Setup (First Time Only)

Open PowerShell and run:

```powershell
cd C:\xampp\htdocs\dnsc-e-clearance-hub
venv\Scripts\activate
pip install -r backend\requirements.txt
```

## 2. Check Your `.env` File

```ini
REGISTRAR_API_URL=http://127.0.0.1:8001/api/v1
DATABASE_PATH=hub.db

REGISTRAR_API_KEY=cd2e9b0220e33c5ec586f4811d37cb04
HUB_HMAC_KEY=7389c340db917e360f302e9ef1d11bdc
HUB_SECRET_KEY=6c029f843f12fa6d6b11b087b138fca7
STARTER_HMAC_KEY=it312-starter-demo-key-change-me

// PASSWORDS FOR DEMO
ADMIN_PASSWORD=Admin@123**
REGISTRAR_PASSWORD=Registrar@123**
LIBRARIAN_PASSWORD=Librarian@123**
CASHIER_PASSWORD=Cashier@123**
OSA_PASSWORD=Osa@123**
STUDENT_PASSWORD=Student@123**
```

## 3. Terminal 1: Start the Mock Registrar

Leave this terminal running.

```powershell
cd C:\xampp\htdocs\dnsc-e-clearance-hub\mock_registrar
$env:REGISTRAR_API_KEY="cd2e9b0220e33c5ec586f4811d37cb04"
python registrar_mock_api.py
```

## 4. Terminal 2: Load the Data

Open another PowerShell terminal and run:

```powershell
cd C:\xampp\htdocs\dnsc-e-clearance-hub
venv\Scripts\activate
python backend\registrar_client.py
python scripts\seed_users.py
```

## 5. Clear Users and Seed Again (Only If Logins Fail)

Run these commands if the user login credentials are not working.

```powershell
python -c "import sys; sys.path.insert(0,'backend'); import db; c=db.get_conn(); c.execute('delete from users'); c.commit(); print('users cleared')"
python scripts\seed_users.py
```

## 6. Holiday Deadline Test (Terminal 2)

This downloads Philippine holidays from [date.nager.at](https://date.nager.at/) and saves them in the database for 30 days.

```powershell
python backend\holidays.py
```
```powershell
python -c "import sys; sys.path.insert(0,'backend'); import db,holidays; print(holidays.deadline_info(db.get_conn()))"
```

It prints the deadline as JSON.

## 7. Daily Hold Summary (Optional, Terminal 2)

```powershell
python scripts\daily_hold_summary.py --force
```

This generates:

```text
logs\hold_summary_<date>.txt
```

The report contains students on hold, organized into separate sections for each office.

**Note:** Without `--force`, the script skips weekends and holidays, following the same holiday-checking logic used for the daily run.

## 8. Drop Folder Import (Optional, Terminal 2)

Run this only if you have Library or Accounting files inside the `drop_folder`.

```powershell
python scripts\process_drop_folder.py
```

## 9. Terminal 2: Start the API

Leave this terminal running.

```powershell
python backend\app.py
```

## 10. Terminal 3: Start the Frontend

Open another PowerShell terminal and run:

```powershell
cd C:\xampp\htdocs\dnsc-e-clearance-hub\frontend
python -m http.server 5500
```

## 11. Open the Application in Your Browser

Visit:

[http://localhost:5500]

## 12. Login Credentials

### Admin

| Username | Password |
|---|---|
| `admin1` | `Admin@123**` |

### Staff

**Roles:** Registrar, Library, Accounting, Student Affairs

| Username | Office | Password |
|---|---|---|
| `registrar1` | Registrar | `Registrar@123**` |
| `librarian1` | Library | `Librarian@123**` |
| `cashier1` | Accounting | `Cashier@123**` |
| `osa1` | Student Affairs | `Osa@123**` |

### Student

| Username | Password |
|---|---|
| `2024-45481` | `Student@123**` |
| `2023-24935` | `Student@123**` |

All students use the same password. Their username is their student ID.

---