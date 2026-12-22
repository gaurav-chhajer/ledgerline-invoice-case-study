# Process map
AP analyst receives an invoice PDF → upload → extract text (OCR if available) → parse labeled invoice fields → validate required fields and arithmetic → match approved vendor and PO in CSV → check duplicate invoice identity and cumulative PO balance under a database transaction → approve, route to review, or reject → persist decision, evidence and stage timestamps → show history and decision details.

Assumptions: synthetic US-dollar procurement ledger, tax inclusive PO ceilings, approved vendor names matched exactly after normalization, tolerance 1% capped at $25. Partial billing requires an explicit marker. No payment is triggered. Approval reserves the invoice against its PO. A mismatch or ambiguous input goes to AP review. Duplicate approved invoice identity is rejected.
