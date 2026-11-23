---
status: accepted
---

# Accept documents as PDF only

Document ingestion accepts only PDFs, even though the current Queens corpus is 96 `.docx` files. We want citations to highlight the passage in the original file, not just in extracted text. A PDF gives a stable address into the original (page plus position on the page) and a standard viewer to draw highlights in. Word files have no fixed pages, so we'd have to invent and maintain our own addressing. We considered extracting plain text straight from `.docx` (cleaner text, simpler offsets) but rejected it because it doesn't lead to highlighting in the original.

## Consequences

- The `.docx` corpus must be converted to PDF before ingestion. That conversion is a corpus-preparation step outside the app, not a supported upload format.
- PDF text extraction is noisier (line breaks, headers, hyphenation). Each chunk stores its page number and character offsets (and positions on the page if the extractor provides them) into the extracted text, so the plain-text embedding can be traced back to the page it came from.
- Scanned or image-only PDFs are out of scope (no OCR).
