# Evaluation baseline report

Run date: 2026-12-24. Model: `openai/gpt-oss-20b`. Confidence threshold: 0.85.

## What this shows, and what it does not

**This is a small synthetic test, not a measure of real-world accuracy.** The 25
invoices are FICTIONAL and were made by our own generator
(`scripts/generate_fictional_invoices.py`, fixed seed), which also wrote the
labels, so the labels are exact by construction. The result shows that the
pipeline works on the cases the generator was designed to produce. It says
nothing about accuracy on real invoices, whose layouts, scans and wording will
differ.

Limitations, stated plainly:

- Small synthetic set from our own generator (25 invoices; 15 development, 10 held-out). Differences of one document are noise, and 100% on a small designed set is not evidence of 100% on real documents.
- **No field was wrong in either run, so the confidence scores are untested as an error signal.** Every score band that holds any fields was entirely correct, so this data cannot show whether a low score predicts a mistake.
- One model, one run for each part, with no repeat runs. The model and its rate limits can change; a result is only valid for the date and model above.

## Data and procedure

- Development part: 15 documents, used while building the system (including to look at results).
- Held-out part: 10 documents, run once, after the confidence threshold was fixed at 0.85.
- The threshold was **not tuned**. On the development part no field was wrong, so the threshold sweep had nothing to show, and the threshold was left at 0.85 (the default the project already had).

History of the runs, recorded as it happened:

1. **First development run: discarded.** 8 of the 15 documents failed with Groq rate limiting (HTTP 429), so those documents had no model answer and the report counted them as wrong. The numbers were meaningless and were thrown away.
2. **Changes made afterwards.** Retry with exponential backoff (honouring `Retry-After`) was added for 429 and 5xx errors; documents whose model call still fails are now reported as "not scored (model unavailable)" and left out of every accuracy number; a pause between documents (`--sleep`, default 2 seconds) was added.
3. **Rule fix made after the first development run.** A low confidence score on an *empty* optional field no longer sends a document to review (this had wrongly sent `missing_due_date` to review). A low score on a field that has a value still does, and missing required fields are still rejected.
4. **Development rerun:** all 15 documents were scored.
5. **Held-out run:** once, after the changes above, with threshold 0.85. All 10 documents were scored.

## Results

### Development part (15 documents, 15 scored, 0 not scored)

Field accuracy (exact match after normalization):

| field | correct | total | accuracy |
|---|---|---|---|
| invoice_number | 15 | 15 | 100.0% |
| invoice_date | 15 | 15 | 100.0% |
| due_date | 15 | 15 | 100.0% |
| vendor_name | 15 | 15 | 100.0% |
| vendor_gstin | 15 | 15 | 100.0% |
| bill_to | 15 | 15 | 100.0% |
| currency | 15 | 15 | 100.0% |
| subtotal | 15 | 15 | 100.0% |
| tax_amount | 15 | 15 | 100.0% |
| total_amount | 15 | 15 | 100.0% |
| payment_terms | 15 | 15 | 100.0% |
| line_items (whole list) | 15 | 15 | 100.0% |

Line items matched by position: 57 of 57.

Totals check:

| | mismatch reported | not reported |
|---|---|---|
| mismatch truly present | 1 | 0 |
| no mismatch present | 0 | 14 |

Final status: 15 of 15 as expected (13 APPROVED, 1 NEEDS_REVIEW, 1 REJECTED). The expected status comes from the rules applied to the ground truth, ignoring confidence scores.

Confidence calibration (accuracy per confidence bin):

| score bin | fields | correct | accuracy in bin |
|---|---|---|---|
| [0.00, 0.50) | 1 | 1 | 100.0% |
| [0.50, 0.70) | 0 | 0 | n/a |
| [0.70, 0.85) | 0 | 0 | n/a |
| [0.85, 0.95) | 0 | 0 | n/a |
| [0.95, 1.00] | 179 | 179 | 100.0% |

### Held-out part (10 documents, 10 scored, 0 not scored)

Field accuracy (exact match after normalization):

| field | correct | total | accuracy |
|---|---|---|---|
| invoice_number | 10 | 10 | 100.0% |
| invoice_date | 10 | 10 | 100.0% |
| due_date | 10 | 10 | 100.0% |
| vendor_name | 10 | 10 | 100.0% |
| vendor_gstin | 10 | 10 | 100.0% |
| bill_to | 10 | 10 | 100.0% |
| currency | 10 | 10 | 100.0% |
| subtotal | 10 | 10 | 100.0% |
| tax_amount | 10 | 10 | 100.0% |
| total_amount | 10 | 10 | 100.0% |
| payment_terms | 10 | 10 | 100.0% |
| line_items (whole list) | 10 | 10 | 100.0% |

Line items matched by position: 45 of 45.

Totals check:

| | mismatch reported | not reported |
|---|---|---|
| mismatch truly present | 1 | 0 |
| no mismatch present | 0 | 9 |

Final status: 10 of 10 as expected (6 APPROVED, 1 NEEDS_REVIEW, 3 REJECTED).

Confidence calibration (accuracy per confidence bin):

| score bin | fields | correct | accuracy in bin |
|---|---|---|---|
| [0.00, 0.50) | 3 | 3 | 100.0% |
| [0.50, 0.70) | 0 | 0 | n/a |
| [0.70, 0.85) | 2 | 2 | 100.0% |
| [0.85, 0.95) | 0 | 0 | n/a |
| [0.95, 1.00] | 115 | 115 | 100.0% |

## How to read the confidence tables

The scores are reported by the model about itself. In these runs every band was fully correct, including the low ones (the 5 held-out fields scored below 0.85 were all right). So the tables give no sign that a low score means an error, and no sign that a high score is safe, because there were no errors to compare against. Treat the scores as unproven until a run that contains real mistakes shows otherwise.
