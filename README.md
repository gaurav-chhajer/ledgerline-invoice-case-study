# Ledgerline | AI Solutions Associate case study — PS-1

A runnable invoice intake and purchase-order decision workflow for AP analysts.

## Start locally
From this directory:
```powershell
python -m pip install -r requirements.txt
python app.py
```
Open http://127.0.0.1:5050. The PDF samples are bundled; no credentials are required.
Run `python verify.py` to execute the six decision scenarios in an isolated temporary database.

## Demo sequence
Use a fresh ledger for your interview. To start an independent session without deleting any earlier history:
```powershell
$env:INVOICE_DB = Join-Path $PWD "data/interview.sqlite3"
python app.py
```

| Input | Expected decision |
| --- | --- |
| Clean invoice | Approved; exact match for PO-1042 |
| Clean invoice again | Rejected; duplicate of approved run |
| Partial billing | Approved; reserves $1,200 of $3,000 |
| Cumulative overrun | Review; $1,900 exceeds remaining $1,800 |
| Missing invoice number | Review; missing critical identifier |
| Amount discrepancy | Review; $980 exceeds $850 PO allowance |

Each stage is streamed from the backend. History, decisions, checks and reservations persist in SQLite. The source text and extracted fields can be inspected and the decision can be exported as JSON.

## Engineering choices
PDFs are parsed directly with PyMuPDF. The extraction supports common line-based invoice labels, reordered fields, different date formats, and comma-separated USD amounts. An OCR pass is attempted for scans when Tesseract is available. Without working OCR, scanned PDFs are routed to review. The local demo uses deterministic parsing and rule-based decision controls; no paid model API or external network is required. Unsupported layouts are routed to review. See PROCESS.md for the decision map. Approval is a simulated reservation in the demonstration ledger, without payment submission.

The process deliberately makes hard financial controls deterministic. Amounts are stored as integer cents, and duplicate detection and PO reservation occur together in a SQLite transaction. A PO can be partially billed only with an explicit partial marker. The full-billing tolerance is 1% of the original PO, capped at $25. Partial billing cannot exceed remaining funds. This dataset uses exact normalized vendor name matching and USD. Real-world extensions would include vendor identifiers, credit notes, line-level matching and stronger extraction confidence for unfamiliar layouts.

## Publish
A Dockerfile is included for a host supporting persistent storage. Build with `docker build -t ledgerline .` and run with `docker run --rm -p 8080:8080 -v ledgerline-data:/app/data ledgerline`. For public hosting use a persistent volume mounted at /app/data or set INVOICE_DB to a persistent storage path. Restrict access to authorized interviewers and use only synthetic PDFs in the public demo.
The submission requires a public hosting URL and a screen recording of the candidate. Those are separate from the locally runnable build.

## Five-minute recording outline
- 0:00–0:40 Show the AP problem and the PO ledger.
- 0:40–1:40 Process the clean PDF; explain each stage and show the extracted fields, PO comparison, and approval.
- 1:40–2:15 Re-run the same PDF and demonstrate duplicate rejection.
- 2:15–3:30 Run partial billing and then cumulative overrun; show why the second invoice needs review.
- 3:30–4:15 Run the missing identifier case and inspect the source text.
- 4:15–5:00 Show the history, explain the tolerance and reservation transaction, and discuss extraction limitations and production improvements.

## Current public demo
https://abroad-manual-lessons-care.trycloudflare.com

This is a Cloudflare Quick Tunnel to the running local Flask app on port 5050. The URL is public while both the local server and tunnel remain running. If the tunnel stops, launch it again with `.tools/cloudflared.exe tunnel --url http://127.0.0.1:5050 --protocol http2 --no-autoupdate` and use the new URL printed by Cloudflare.

## Render cloud deployment
The repository root includes `render.yaml`, which provisions a Docker-based free Render web service and a free Render Postgres database. Push this repository to GitHub, GitLab, or Bitbucket, then create a Render Blueprint using that repository. The database connection is injected by Render; local development continues to use SQLite. The free web service may take about a minute to wake after inactivity, and the free Postgres database expires after 30 days. For a longer-lived installation choose an appropriate paid database plan before expiry.
