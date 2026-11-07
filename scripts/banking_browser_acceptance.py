"""Browser scenarios for the disposable banking example used by Docker acceptance."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import time

from playwright.sync_api import expect, sync_playwright
from reportlab.pdfgen.canvas import Canvas
from xlwt import Workbook

from test_docker_acceptance import banking_rows, wait_for_watcher


def hide_xls_format(project):
    manifest = project / ".datapath/resources/banking/index.json"
    original = manifest.read_text()
    configuration = json.loads(original)
    for key, name in (
        ("extractionFormats", "bulgarian_debit_credit_statement_xls"),
        ("sourceFormats", "bulgarian_debit_credit_statement_xls"),
        ("contractMappings", "bulgarian_statement_transactions"),
    ):
        configuration[key] = [item for item in configuration[key] if item["id"] != name]
    manifest.write_text(json.dumps(configuration))
    return manifest, original


def statement_pdf(path):
    canvas = Canvas(str(path), pagesize=(680, 400), invariant=1)
    canvas.drawString(20, 360, "Transaction history")
    columns = [20, 145, 230, 340, 465, 530, 600]
    for y, cells in (
        (320, ["Time", "Value date", "Type", "Description", "Amount", "Currency", "Status"]),
        (295, ["15.07.2026 12:34", "15.07.2026", "POS Payment", "Synthetic PDF", "-5.25", "EUR", "Booked"]),
    ):
        for x, cell in zip(columns, cells):
            canvas.drawString(x, y, cell)
    canvas.save()


def statement_xls(path, description, amount, day):
    workbook = Workbook()
    sheet = workbook.add_sheet("Worksheet")
    rows = [
        ["Transactions"], ["Client details"], ["Account holder", "Synthetic owner"],
        ["Client number", "0001"], ["Transaction date: synthetic"], ["Client details"],
        ["Account holder", "Synthetic owner"], ["Client number", "0001"],
        ["Transaction date", "Type", "Description", "Details", "Debit", None, "Credit"],
        [None, None, None, None, "Amount", "Currency", "Amount", "Currency"],
        [f"{day}.07.2026 12:34", "POS Payment", description, "Synthetic reference", amount, "EUR"],
    ]
    for row, cells in enumerate(rows):
        for column, value in enumerate(cells):
            if value is not None:
                sheet.write(row, column, value)
    workbook.save(str(path))


def run_browser_scenarios(port, state, fixtures, restore):
    pdf, xls, next_xls = (fixtures / name for name in ("statement.pdf", "original.xls", "next.xls"))
    statement_pdf(pdf)
    statement_xls(xls, "Synthetic XLS", 6.25, 16)
    statement_xls(next_xls, "Synthetic next XLS", 7.25, 17)
    corrupt = fixtures / "damaged.pdf"
    corrupt.write_bytes(b"not a PDF")
    origin = f"http://127.0.0.1:{port}"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get("DATAPATH_TEST_CHROMIUM"))
        page = browser.new_page()
        page.set_default_timeout(15_000)
        api = page.request
        source = api.post(origin + "/api/forms", data={
            "type": "bank_source_instance", "name": "Synthetic browser source",
            "subject_id": "browser-acceptance", "provider_id": "icard", "statement_timezone": "Africa/Johannesburg",
        })
        assert source.ok, source.text()
        source_id = source.json()["uuid"]

        def upload(path):
            page.goto(f"{origin}/banking/{source_id}")
            page.get_by_label("Bank statement (XLS, XLSX, CSV, TSV or PDF)").set_input_files(path)
            with page.expect_response(lambda response: response.url.endswith("/api/forms")
                                      and response.request.method == "POST") as submission:
                page.get_by_role("button", name="Upload", exact=True).click()
            return submission.value

        expected = []

        def require_rows():
            rows = [(row["description"], row["value"], row["currency"],
                     datetime.fromisoformat(row["occurred_at"]))
                    for row in banking_rows(port) if row["subject_id"] == "browser-acceptance"]
            assert rows == expected, rows

        def check_row(filename, status):
            page.goto(origin + "/banking/uploads")
            row = page.get_by_role("row").filter(has=page.get_by_role("button", name=filename, exact=True))
            expect(row.get_by_text(status, exact=True)).to_be_visible()

        def accept_row(description, amount, day, hour=9):
            expected.append((description, amount, "EUR", datetime(2026, 7, day, hour, 34, tzinfo=timezone.utc)))
            require_rows()

        result = upload(pdf)
        assert result.ok, result.text()
        check_row(pdf.name, "completed")
        accept_row("Synthetic PDF", -5.25, 15, hour=10)
        print("PASS browser-pdf", flush=True)

        result = upload(corrupt)
        assert 400 <= result.status < 500, result.text()
        expect(page.get_by_role("alert")).to_be_visible()
        require_rows()
        print("PASS browser-corrupt-pdf", flush=True)

        result = upload(xls)
        assert result.status == 202, result.text()
        job_id = result.json()["jobId"]
        check_row(xls.name, "needs agent")
        require_rows()
        items = api.get(origin + "/api/processing/attention").json()["items"]
        item = next(item for item in items if item["jobId"] == job_id)
        status_path = state / "diagnostics/source-watcher.json"
        previous = json.loads(status_path.read_text()).get("lastSuccessAt") if status_path.exists() else None
        manifest, original = restore
        volumes = json.loads((state / "storage.compose.json").read_text())["services"]["form-api"]["volumes"]
        banking_root = next(Path(volume["source"]) for volume in volumes if volume["target"] == "/data/banking")

        def activate(contents):
            pending = manifest.with_suffix(".next")
            pending.write_text(contents)
            pending.replace(manifest)

        # Model historical imports whose timestamps were stored before the zone
        # was recorded, on this disposable test database only.
        with sqlite3.connect(banking_root / "banking.sqlite") as db:
            db.executescript("""
                UPDATE bank_statement_imports SET statement_timezone=NULL;
                UPDATE bank_source_instances SET statement_timezone=NULL;
                CREATE TABLE IF NOT EXISTS bank_import_migrations (id TEXT PRIMARY KEY);
                CREATE TRIGGER reject_acceptance_migration BEFORE INSERT ON bank_import_migrations
                BEGIN SELECT RAISE(ABORT, 'acceptance migration fault'); END;
            """)
        activate(original)
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            current = json.loads(status_path.read_text()) if status_path.exists() else {}
            if current.get("status") == "failed":
                break
            if current.get("status") == "invalid":
                raise AssertionError(current)
            time.sleep(1)
        else:
            raise AssertionError("Candidate unexpectedly passed with a migration fault")
        require_rows()
        check_row(xls.name, "needs agent")
        print("PASS upgrade-failed-candidate", flush=True)
        with sqlite3.connect(banking_root / "banking.sqlite") as db:
            db.execute("DROP TRIGGER reject_acceptance_migration")
        activate(original + "\n")
        wait_for_watcher(state, previous, current["lastAttemptAt"])
        expected.clear()
        accept_row("Synthetic PDF", -5.25, 15)
        print("PASS upgrade-populated-candidate", flush=True)

        resumed = api.post(origin + "/api/processing/resume", data={
            "jobId": job_id, "revision": item["revision"], "sourceInstanceId": source_id,
        })
        assert resumed.ok and resumed.json()["status"] == "completed", resumed.text()
        check_row(xls.name, "completed")
        # Replay preserves the timezone captured when the file entered the queue.
        # A new upload uses the source's migrated timezone.
        accept_row("Synthetic XLS", -6.25, 16, hour=10)
        print("PASS browser-format-onboarding", flush=True)

        result = upload(next_xls)
        assert result.status in (200, 201), result.text()
        check_row(next_xls.name, "completed")
        accept_row("Synthetic next XLS", -7.25, 17)
        print("PASS browser-known-xls", flush=True)
        browser.close()
