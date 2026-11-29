# Investor deck — الفائق يمن

Arabic (RTL) A4-landscape PDF, 10 pages: `alfaeq-yemen-investor-deck.pdf`.

## Rebuild

```bash
python3 docs/marketing/build_mockups.py   # renders the 3 phone screens (needs chromium + Noto Arabic)
python3 docs/marketing/build_deck.py      # renders deck.pdf next to the screens
```

Both scripts write into `/tmp/deck`; copy the outputs here afterwards.

## Requirements

```bash
sudo apt-get install -y fonts-noto-core chromium poppler-utils tesseract-ocr tesseract-ocr-ara
pip install pillow
```

Arabic needs `fonts-noto-core` — without it every glyph renders as a tofu box.
`chromium --headless --print-to-pdf` produces the PDF; `pdftoppm` + `tesseract -l ara`
verify the rendered pages (OCR is the only reliable check, because `pdftotext`
reorders bidi text and makes correct pages look corrupted).

## Ground rules for this deck

- Every number is verifiable: catalogue/statistics come from the production
  Supabase REST API, screen/service counts from `lib/screens` and `lib/services`.
- No projected growth, GMV, user or revenue figures. The deck states plainly that
  commercial traction is still early and that this round funds it. An investor
  who finds an invented number stops trusting the rest.
- Phone screens are rendered from the app's real brand tokens
  (`#0B6E4F` seed, `#F7F9F8` scaffold, Noto Sans Arabic) and real product rows
  pulled from the catalogue. They are illustrative reconstructions, not captures
  of authenticated screens — the live app sits behind a login.
- Re-verify the counts before reusing the deck:
  `ls lib/screens/*.dart | wc -l` and `ls lib/services/*.dart | wc -l`.
