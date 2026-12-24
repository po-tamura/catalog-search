"""Prepare delivery in a disposable checkout; caller controls commit and deployment."""
import contextlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import sync_catalog_dev as sync
from validate_candidate import audit
from auto_sync_stage import stage
from auto_delivery_receipt import write, verify
from release_gate import verify_site

def main():
    required = {"SYNC_WRITE":"0","CATALOG_WRITE_MODE":"preview",
                "CATALOG_COMPANY_SEARCH":"1","CATALOG_COMPANY_GROUPS":"1",
                "CATALOG_TITLE_PREVIEW":"0"}
    if any(os.getenv(k)!=v for k,v in required.items()):
        raise ValueError("Invalid sync settings")
    if subprocess.check_output(["git","status","--porcelain","--untracked-files=no"],cwd=sync.ROOT):
        raise ValueError("Tracked checkout changes detected")
    receipt = sync.ROOT / "scripts/auto_delivery_receipt.json"
    if receipt.exists():
        verify(sync.ROOT)
    else:
        verify_site(sync.ROOT)
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.devnull,"w") as sink, contextlib.redirect_stdout(sink):
            old, rows, props = sync.main()
            summary = audit(Path(tmp),old,rows,props)
        if summary["review_required"] or summary["removed"]:
            raise ValueError("Manual review required")
        env = {k:v for k,v in os.environ.items() if not k.startswith("NOTION_")}
        result = subprocess.run(["node","scripts/test_candidate_browser.cjs",
                                 str(Path(tmp)/"candidate.json"),str(Path(tmp)/"employee.json")],
                                cwd=sync.ROOT,env=env,capture_output=True,text=True)
        if result.returncode:
            raise ValueError("Browser validation failed")
        coverage = {(x["engine"],x["app"]) for x in json.loads(result.stdout)}
        if coverage != {(e,a) for e in ("chromium","webkit") for a in ("dev","live")}:
            raise ValueError("Incomplete browser coverage")
        changed = stage(sync.ROOT,rows,summary)
        if changed or not receipt.exists():
            write(sync.ROOT,summary)
        verify(sync.ROOT)
        print(json.dumps({"changed":changed,"dev":summary["count"],"live":summary["employee_count"]}))
if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        allowed = {"Unsafe public text", "Unsafe company search text", "Flagged public candidate", "PDF link mismatch", "Missing known rows; no write", "Duplicate ID", "Invalid status", "Invalid size", "Invalid approval", "Missing linked company", "Incomplete company relation", "Verified title changed; review required", "Invalid sync settings", "Tracked checkout changes detected", "Manual review required", "Browser validation failed", "Incomplete browser coverage"}
        reason = str(exc) if str(exc) in allowed else type(exc).__name__
        raise SystemExit("Delivery preparation failed: " + reason + "; do not commit or deploy") from None
