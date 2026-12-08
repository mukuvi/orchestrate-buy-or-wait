# Usage Report

Run: 2026-12-08 22:06:55
Requests processed: 250
Images read with OCR: 16
Wall clock runtime: 183.3 seconds
Requests per second: 1.36

## Model usage

Provider: none
Model: none
Model calls: 0
Input tokens: 0
Output tokens: 0
Total tokens: 0
Average tokens per request: 0
Estimated total cost: USD 0.00
Estimated cost per request: USD 0.00

## Notes

The agent runs fully offline. Cash flow reconstruction, plan generation, spending change search, and explanation writing are deterministic Python code, so the run makes no model calls and consumes no tokens.

The only external tool used is the local OCR engine for the supplied receipt images. Tesseract 5.5.4 was used for the run above. If tesseract is not installed, the agent skips image extraction and records no amount for those rows.

Repeated runs on the same dataset produce the same output file.
