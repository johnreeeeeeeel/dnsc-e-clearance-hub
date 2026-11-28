"""Phase 0 self-check. Run from the project root:  python scripts/phase0_check.py
Starts its own copy of the mock Registrar on port 8011 (stop your own one first if you like).
Uses only the Python standard library."""
import hashlib, hmac, json, os, subprocess, sys, time, urllib.request, urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
DEMO_KEY = b"it312-starter-demo-key-change-me"   # public starter key (in the kit README)
results = []

def check(name, ok, hint=""):
    results.append(ok)
    print(("[PASS] " if ok else "[FAIL] ") + name + ("" if ok else "\n       -> " + hint))

def read_env(path=".env"):
    env = {}
    if not os.path.exists(path):
        return env
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env

def git(*args):
    try:
        r = subprocess.run(["git", *args], capture_output=True, text=True)
        return r.returncode, r.stdout
    except FileNotFoundError:
        return None, ""

# ---------- 1. structure ----------
print("\n== 1. Project structure ==")
need = ["backend/app.py", "backend/db.py", "backend/security.py", "backend/registrar_client.py",
        "backend/holidays.py", "backend/importers/library_xml.py", "backend/importers/accounting_csv.py",
        "frontend/index.html", "frontend/js/api.js", "scripts/process_drop_folder.py",
        "mock_registrar/registrar_mock_api.py", "mock_registrar/registrar_students.json",
        "docs/decisions.md", ".env.example", ".gitignore", "README.md"]
missing = [f for f in need if not os.path.exists(f)]
check("All key files and folders exist", not missing, "missing: " + ", ".join(missing))

# ---------- 2. secrets hygiene ----------
print("\n== 2. Secrets and Git ==")
env = read_env()
check(".env exists", bool(env), "copy .env.example to .env and fill it in")
for k in ("REGISTRAR_API_KEY", "HUB_HMAC_KEY", "HUB_SECRET_KEY"):
    v = env.get(k, "")
    check(f"{k} is set to your own value", len(v) >= 16 and v != "change-me", f"edit {k} in .env (use secrets.token_hex(16))")
check("HUB_HMAC_KEY is not the public demo key", env.get("HUB_HMAC_KEY", "").encode() != DEMO_KEY,
      "your own system needs its own key")
gi = open(".gitignore", encoding="utf-8").read().splitlines() if os.path.exists(".gitignore") else []
check(".gitignore ignores .env", ".env" in [l.strip() for l in gi], "add a line '.env' to .gitignore")

code, out = git("rev-parse", "--is-inside-work-tree")
if code is None:
    print("[SKIP] git not found on PATH, skipping Git checks")
elif code != 0:
    print("[SKIP] not a Git repo yet (git init), skipping Git checks")
else:
    _, tracked = git("ls-files", ".env")
    check(".env is NOT tracked by Git", tracked.strip() == "", "run: git rm --cached .env")
    leaked = []
    for k in ("REGISTRAR_API_KEY", "HUB_HMAC_KEY", "HUB_SECRET_KEY"):
        v = env.get(k, "")
        if len(v) >= 16:
            c, o = git("log", "--all", "--oneline", "-S" + v)
            if o.strip():
                leaked.append(k)
    check("None of your key values appear in Git history", not leaked,
          "found in history: " + ", ".join(leaked) + " -> generate NEW keys and tell your lead (10-point penalty if left)")
    _, ga = git("check-attr", "text", "drop_folder/library_export_2026-11-20.xml")
    check(".gitattributes protects signed files (-text)", "unset" in ga, "create .gitattributes with: drop_folder/*   -text")

# ---------- 3. signed files ----------
print("\n== 3. Signed import files (R14) ==")
def verify(path):
    try:
        m = json.load(open(path + ".manifest.json", encoding="utf-8"))
    except Exception as e:
        return "no manifest: %s" % e
    body = json.dumps({k: v for k, v in m.items() if k != "signature"}, sort_keys=True, separators=(",", ":")).encode()
    if not hmac.compare_digest(hmac.new(DEMO_KEY, body, hashlib.sha256).hexdigest(), m["signature"]):
        return "signature invalid"
    if hashlib.sha256(open(path, "rb").read()).hexdigest() != m["sha256"]:
        return "hash mismatch"
    return "OK"
for f in ("drop_folder/accounting_balances_2026-11-20.csv", "drop_folder/library_export_2026-11-20.xml"):
    r = verify(f) if os.path.exists(f) else "file missing"
    hint = "file bytes changed (CRLF?). Re-copy it from the zip and keep .gitattributes" if r == "hash mismatch" else r
    check(f"{os.path.basename(f)} verifies OK", r == "OK", hint)
r = verify("tamper_tests/accounting_balances_2026-11-20.csv") if os.path.exists("tamper_tests/accounting_balances_2026-11-20.csv") else "file missing"
check("Tampered file is REJECTED (hash mismatch)", r == "hash mismatch", f"got: {r}")

# ---------- 4. mock registrar ----------
print("\n== 4. Mock Registrar API (R5 error cases) ==")
PORT = 8011
BASE = f"http://127.0.0.1:{PORT}/api/v1"
KEY = env.get("REGISTRAR_API_KEY", "")
srv = None
def call(path, key=KEY):
    req = urllib.request.Request(BASE + path, headers={"X-API-Key": key} if key is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read()), dict(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), dict(e.headers)
try:
    if not KEY:
        raise RuntimeError("REGISTRAR_API_KEY missing in .env")
    e2 = dict(os.environ, REGISTRAR_API_KEY=KEY, PORT=str(PORT))
    srv = subprocess.Popen([sys.executable, "mock_registrar/registrar_mock_api.py"], env=e2,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(30):
        try:
            urllib.request.urlopen(BASE + "/health", timeout=1); break
        except Exception:
            time.sleep(0.2)
    s, b, _ = call("/students?page=1&size=10")                              # request 1
    check("GET /students returns 200 with 10 students", s == 200 and len(b.get("data", [])) == 10, f"status {s}")
    check("Total is 40 students", b.get("total") == 40, f"total={b.get('total')}")
    s, _, _ = call("/students?page=1&size=10", key="wrong-key")             # 2
    check("Wrong API key -> 401", s == 401, f"status {s}")
    s, _, _ = call("/students/9999-99999")                                  # 3
    check("Unknown student -> 404", s == 404, f"status {s}")
    s, _, _ = call("/students?page=1&size=50")                              # 4
    check("size=50 -> 400", s == 400, f"status {s}")
    s, b, _ = call("/students/2025-81367")                                  # 5
    check("LOA student 2025-81367 found with status LOA", s == 200 and b.get("status") == "LOA", f"status {s}")
    s, b, _ = call("/students?page=4&size=10")                              # 6
    check("Last page has_next = false", s == 200 and b.get("has_next") is False, f"status {s}")
    for _ in range(3):                                                      # 7-9
        call("/students?page=1&size=1")
    s, b, h = call("/students?page=1&size=10")                              # 10
    check("10th request -> 503 with Retry-After", s == 503 and h.get("Retry-After") == "2", f"status {s}, headers {h}")
    s, _, _ = call("/students?page=2&size=10")                              # 11
    check("Request after the 503 works again", s == 200, f"status {s}")
except Exception as e:
    check("Mock Registrar test ran", False, str(e))
finally:
    if srv:
        srv.terminate()

# ---------- 5. decisions ----------
print("\n== 5. Team decisions ==")
d = open("docs/decisions.md", encoding="utf-8").read() if os.path.exists("docs/decisions.md") else ""
check("decisions.md has the LOA rule", "LOA" in d and len(d) > 200, "write roles + LOA rule + deadline N in docs/decisions.md")
check("decisions.md lists the roles", "API developer" in d, "add the role table with member names")

print(f"\n{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
