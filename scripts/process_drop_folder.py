# pyright: reportMissingImports=false
"""R1: process the drop folder.

For every data file in drop_folder/ (.xml = Library, .csv = Accounting) this script:
  1. runs the importer, which first verifies the signed manifest (R14: tampered and replayed files
     are refused before any record is read),
  2. writes a timestamped log in logs/,
  3. moves the processed file and its manifest out of drop_folder/:
       IMPORTED        -> archive/<timestamp>/
       REJECTED        -> archive/rejected/<timestamp>/   (tampered, replayed, bad format ...)
     A file whose manifest has not arrived yet (NO_MANIFEST) or when STARTER_HMAC_KEY is missing
     (NO_KEY) stays in drop_folder/ so it can be retried.

Run from the project root:
    python scripts/process_drop_folder.py            # import files already in drop_folder/
    python scripts/process_drop_folder.py --sync     # sync the Registrar list first

Exit code: 0 = all files imported, 1 = at least one file rejected or failed.
"""
import argparse
import logging
import os
import shutil
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))
sys.path.insert(0, os.path.join(ROOT, "backend", "importers"))
import accounting_csv  # noqa: E402
import config  # noqa: E402
import db  # noqa: E402
import library_xml  # noqa: E402

DROP_DIR = os.path.join(ROOT, "drop_folder")
ARCHIVE_DIR = os.path.join(ROOT, "archive")
LOG_DIR = os.path.join(ROOT, "logs")
IMPORTERS = {".xml": library_xml, ".csv": accounting_csv}
KEEP_IN_DROP = {"NO_MANIFEST", "NO_KEY"}        # retry later; do not move


def setup_logging(stamp):
    os.makedirs(LOG_DIR, exist_ok=True)
    log = logging.getLogger("drop")
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s")
    for handler in (logging.FileHandler(os.path.join(LOG_DIR, f"process_{stamp}.log"), encoding="utf-8"),
                    logging.StreamHandler()):
        handler.setFormatter(fmt)
        log.addHandler(handler)
    return log


def move_to(folder, path):
    """Move a data file and its manifest into folder. Returns True if the data file moved."""
    os.makedirs(folder, exist_ok=True)
    for p in (path, path + ".manifest.json"):
        if os.path.exists(p):
            shutil.move(p, os.path.join(folder, os.path.basename(p)))
    return not os.path.exists(path)


def process_file(path, conn, stamp, log):
    """Import one file. Returns "ok", "rejected", "waiting" or "error"."""
    name = os.path.basename(path)
    importer = IMPORTERS[os.path.splitext(name)[1].lower()]
    try:
        result = importer.import_file(path, conn)
    except Exception as e:                       # importer rolled back; leave the file for a retry
        log.error("%s: importer crashed, file left in drop_folder: %s", name, e)
        return "error"

    if result["status"] == "IMPORTED":
        log.info("%s: IMPORTED  records=%d accepted=%d rejected=%d",
                 name, result["records"], result["accepted"], result["rejected"])
        folder, outcome = os.path.join(ARCHIVE_DIR, stamp), "ok"
    elif result["code"] in KEEP_IN_DROP:
        log.warning("%s: %s (%s). Left in drop_folder.", name, result["code"], result["message"])
        return "waiting"
    else:
        log.error("%s: REJECTED  %s (%s)", name, result["code"], result["message"])
        folder, outcome = os.path.join(ARCHIVE_DIR, "rejected", stamp), "rejected"

    if move_to(folder, path):
        log.info("%s: moved to %s", name, os.path.relpath(folder, ROOT))
    else:
        log.error("%s: could not be moved out of drop_folder (is it open in another program?)", name)
        return "error"
    return outcome


def main():
    parser = argparse.ArgumentParser(description="Process the e-Clearance drop folder (R1).")
    parser.add_argument("--sync", action="store_true", help="sync the Registrar student list first")
    args = parser.parse_args()

    stamp = datetime.now(config.PH_TZ).strftime("%Y%m%d_%H%M%S")
    log = setup_logging(stamp)
    os.makedirs(DROP_DIR, exist_ok=True)
    db.init_db()
    conn = db.get_conn()
    problems = 0
    try:
        if args.sync:
            import registrar_client
            try:
                log.info("registrar sync: %s", registrar_client.sync_students(conn))
            except registrar_client.RegistrarError as e:
                log.error("registrar sync failed: %s", e)
                problems += 1
        if not db.student_ids(conn):
            log.error("No students in the database. Library and Accounting rows would all be "
                      "rejected (NOT_IN_REGISTRAR). Run with --sync first.")
            return 1

        files = sorted(f for f in os.listdir(DROP_DIR)
                       if os.path.splitext(f)[1].lower() in IMPORTERS)
        if not files:
            log.info("drop_folder is empty: nothing to do.")
        for f in files:
            if process_file(os.path.join(DROP_DIR, f), conn, stamp, log) in ("rejected", "error"):
                problems += 1
    finally:
        conn.close()
    log.info("done. problems=%d", problems)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())