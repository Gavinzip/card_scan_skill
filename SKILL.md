---
name: renaiss-card-scan
description: Use when the user wants to identify TCG cards from image files through the Renaiss card scanner API, get the top candidate's SNKRDUNK product_id directly, inspect or warm the API, detect multiple cards, or request the server-side market report with Raw/A and PSA 10 prices, Markdown, and TCGPro poster output without doing client-side SNKR or PriceCharting scraping or local Playwright poster rendering.
---

# Renaiss Card Scan

## Purpose

This skill is a thin entry point for the Renaiss card scanner service. The server is the source of truth for recognition, SNKR product metadata, Raw/A and PSA 10 prices, Markdown reports, and TCGPro poster generation.

Default API base:

```text
https://renaissscan.zeabur.app
```

Override it with `CARD_SCAN_API_BASE` or `--api-base`, for example `http://127.0.0.1:8080`.

## Core Rules

- Do not scrape SNKRDUNK, PriceCharting, or other market sources from the skill.
- Do not run local Playwright/browser poster generation from the skill.
- For price, report, or poster requests, call the same card scan server's `/market-report` endpoint when it is available, then download the returned report files locally.
- Do not present temporary `/reports/...` server URLs as the final answer unless the user explicitly asks for links or debug details. Deliver local files/artifacts instead.
- Before claiming production supports reports/posters, check `/openapi.json` or `/api`. If `/market-report` is not present, say production has not deployed that endpoint yet and offer to use a local/dev API base if one is available.
- For SNKR product IDs, use the top scanner candidate directly: `results[0].snkr.product_id`.
- If the top candidate has no SNKR ID, say it is missing. Do not invent a product ID.
- If several candidates are returned, show the top candidate first and list the remaining candidates for manual choice.
- Do not require `resolution_source`, `confidence`, or `ambiguity_reason`; only include those fields if the server itself returns them.
- Always surface crop health and fallback information. If `tcgp_obb_model_exists=false`, `tcgp_obb_model_loaded=false`, or `crop.fallback_used=true`, mention it.

## Recognition Workflow

1. Make sure the user supplied a local image path or an accessible uploaded image file.
2. Run a health check unless the user asks to skip it:

```bash
python3 ~/.codex/skills/renaiss-card-scan/scripts/recognize_card.py health
```

3. Recognize a single card:

```bash
python3 ~/.codex/skills/renaiss-card-scan/scripts/recognize_card.py recognize /absolute/path/to/card.jpg
```

The helper defaults to:

- `crop=true`
- `crop_mode=tcgp_obb`
- `fallback_to_original=true`
- `top_k=5`
- `per_index_top_k=5`
- `language_rerank=true`
- `language_ocr=true`
- `slab_barcode_lookup=true`

4. In the user response, report:

- top card identity: name, set, number/card code, language, variant/edition if available
- top SNKR product ID directly from the top candidate
- SNKR URL and price if already returned by the API
- crop status, fallback status, and any health warnings
- candidate list when useful

## Multi-Card Detection

Use `/detect-cards` only when the user wants card boxes/crops or a photo contains many cards:

```bash
python3 /Users/xiecongfeng/.codex/skills/renaiss-card-scan/scripts/recognize_card.py detect /absolute/path/to/binder.jpg
```

Use `/recognize-cards` only when the server-side multi-card recognition endpoint is needed. See `references/api_contract.md` for endpoint details before using it directly.

## Price And Poster Requests

If the user asks to check prices, produce the text report, or generate a poster, use `/market-report` directly. This endpoint uploads the image once, runs recognition server-side, uses the top candidate's SNKRDUNK `product_id`, fetches SNKRDUNK trading histories, applies IQR outlier filtering, and returns Raw/A plus PSA 10 market data.

Typical request:

```bash
python3 ~/.codex/skills/renaiss-card-scan/scripts/recognize_card.py report /absolute/path/to/card.jpg
```

The helper downloads the generated files by default and prints `local_files`. Use those local paths in the final answer. In Codex desktop, render image artifacts with Markdown image tags and link the text report file, for example:

```markdown
[market_report.md](/absolute/path/card_scan_reports/<report_id>/market_report.md)
![profile poster](/absolute/path/card_scan_reports/<report_id>/poster_profile.png)
![market data poster](/absolute/path/card_scan_reports/<report_id>/poster_market_data.png)
```

If a specific destination is needed:

```bash
python3 ~/.codex/skills/renaiss-card-scan/scripts/recognize_card.py report /absolute/path/to/card.jpg \
  --output-dir /absolute/path/to/output-folder
```

Use response fields:

- `recognition` for the scanner result
- `snkr.product_id`, `snkr.url`, `snkr.history_status`
- `prices.raw_A` for Raw/A latest, IQR average, counts, and excluded outliers
- `prices.psa_10` for PSA 10 latest, IQR average, counts, and excluded outliers
- `prices.fx_rate` for the live USD/JPY rate the server used when converting SNKRDUNK JPY histories to USD
- `markdown` for the text report body
- `local_files.markdown`, `local_files.profile`, and `local_files.market_data` from the helper output as the deliverable files
- `files.markdown.url`, `files.profile.url`, and `files.market_data.url` only as internal transport/debug links

- Poster output must use the existing TCGPro poster design from the server, not an ad hoc layout. The server-side implementation is based on `image_generator.generate_report(...)` from `https://github.com/Gavinzip/Tcg_pro_bot.git`, using the v3 templates `templates/v3/ai_studio_code (1).html` and `templates/v3/ai_studio_code.html`.
- Market posters and text reports should directly show both Raw and PSA 10 prices when SNKRDUNK history data is available. Treat Raw as SNKRDUNK condition `A` unless the server returns a stricter raw bucket, and treat PSA 10 as condition `PSA 10`. Include latest, average, count, and source/product_id.
- Do not append a separate Raw-vs-PSA price strip outside the TCGPro template. Put Raw pricing into the market-data poster itself: the former PriceCharting panel should become a clearly labeled Raw/A price trend/table when Raw history data is available.
- Apply IQR quartile outlier filtering per bucket before charting or averaging market prices: keep records from `Q1 - 1.5*IQR` through `Q3 + 1.5*IQR`, and disclose how many records were excluded.
- Text reports should follow a compact TCGPro Markdown shape: disclaimer, `# MARKET REPORT GENERATED`, card identity, direct Raw/A and PSA 10 price summary, recent transaction sections, IQR-filtered statistics, and source links.
- Do not include the older prose-heavy sections by default: `市場熱度`, `卡片特點`, `收藏價值`, `競技頻率`.
- Do not append AI analysis by default. Do not run separate client-side AI analysis in the skill.
- The server may temporarily store generated files so the helper can download them. Treat those URLs as implementation detail; final user-facing output should be the downloaded Markdown and PNG files.
- If `/market-report` is missing from the selected API base, say that this server currently returned only recognition/SNKR metadata and that report/poster generation requires a deployment with `/market-report`.
- If `/recognize` already returned `snkr.min_price` or `snkr.min_price_format`, it is safe to display that value as server-provided data.

## Reference

Read `references/api_contract.md` when you need endpoint parameters, response fields, CORS notes, or direct curl examples.
