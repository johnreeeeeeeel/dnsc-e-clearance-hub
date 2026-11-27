# DNSC e-Clearance Hub (IT312 Track A)
Stack: Python (Flask) + SQLite backend, HTML/CSS/JS frontend.

## Run
1. cp .env.example .env  (fill in your own keys; never commit .env)
2. pip install -r backend/requirements.txt
3. Mock Registrar: cd mock_registrar && REGISTRAR_API_KEY=<key> python3 registrar_mock_api.py
4. Importer: python3 scripts/process_drop_folder.py
5. Hub API: python3 backend/app.py
6. Frontend: open frontend/index.html (or serve with: python3 -m http.server 5500 --directory frontend)

Starter demo key (starter files only): see docs/STARTER_KIT_README.md
