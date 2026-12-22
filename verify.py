import io
import json
import tempfile
from pathlib import Path
import app

with tempfile.TemporaryDirectory() as directory:
    app.DB = Path(directory) / "test.sqlite3"
    client = app.app.test_client()
    cases = [
        ("happy.pdf", "Approved"),
        ("happy.pdf", "Rejected"),
        ("partial.pdf", "Approved"),
        ("overrun.pdf", "Review"),
        ("missing.pdf", "Review"),
        ("variance.pdf", "Review"),
    ]
    for filename, expected in cases:
        response = client.post("/api/run", data={"sample": filename})
        result = json.loads(response.data.decode().strip().splitlines()[-1])["run"]
        assert result["status"] == expected, result
        print(filename, result["status"], result["reason"])
    with open("samples/happy.pdf", "rb") as file:
        uploaded = client.post("/api/run", data={"file": (io.BytesIO(file.read()), "renamed.pdf")})
    assert json.loads(uploaded.data.decode().splitlines()[-1])["run"]["status"] == "Rejected"
    invalid = client.post("/api/run", data={"file": (io.BytesIO(b"invalid pdf"), "invalid.pdf")})
    assert json.loads(invalid.data.decode().splitlines()[-1])["run"]["status"] == "Review"
    assert len(client.get("/api/runs").json) == len(cases) + 2
    ledger = client.get("/api/orders").json
    assert next(o for o in ledger if o["po_id"] == "PO-1078")["used"] == 120000
    assert client.get("/").status_code == 200
    assert client.get("/samples/happy.pdf").data.startswith(b"%PDF")
    print("All end-to-end checks passed.")

