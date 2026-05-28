# Renaiss Card Scan API Contract

## Base URLs

- Production API: `https://renaissscan.zeabur.app`
- Machine-readable OpenAPI: `https://renaissscan.zeabur.app/openapi.json`
- Swagger UI: `https://renaissscan.zeabur.app/docs`
- Local dev default: `http://127.0.0.1:8080`

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api` | Basic API information |
| `GET` | `/health` | Service, model, index, OCR, crop status |
| `POST` | `/warmup` | Preload indexes/models |
| `POST` | `/detect-cards` | Detect/crop cards without recognition |
| `POST` | `/recognize` | Single-card recognition |
| `POST` | `/recognize-cards` | Multi-card detection plus recognition |
| `POST` | `/market-report` | Recognition plus SNKRDUNK Raw/A and PSA 10 prices, Markdown report, and TCGPro poster files |
| `GET` | `/reports/{report_id}/{filename}` | Temporary generated Markdown/PNG report file route used by helpers to download local artifacts |
| `GET` | `/reference-images/...` | Reference image route used by results |

All image uploads use `multipart/form-data` with field name `file`.

## Single Card Recognition

```bash
curl -X POST "https://renaissscan.zeabur.app/recognize?crop=true&crop_mode=tcgp_obb&fallback_to_original=true&top_k=5&per_index_top_k=5&language_rerank=true&language_ocr=true" \
  -F "file=@/path/to/card.jpeg"
```

Important parameters:

| Parameter | Typical value | Notes |
| --- | --- | --- |
| `crop` | `true` | Enable server crop |
| `crop_mode` | `tcgp_obb` | Other modes include `auto`, `yolo`, `u2netp`, `contour`, `fixed_inner_card`, `original` |
| `fallback_to_original` | `true` | Keep recognition going if crop fails, but report fallback |
| `top_k` | `5` | Results to return |
| `per_index_top_k` | `5` | Candidates per configured index |
| `language_rerank` | `true` | Language rerank |
| `language_ocr` | `true` | OCR-based language hint |
| `language_ocr_engine` | `rapidocr` | Default OCR engine |
| `card_code_ocr` | server default | OCR card number/code |
| `visual_rerank` | `false` by default | SigLIP visual rerank when explicitly needed |
| `slab_barcode_lookup` | `true` | Slab barcode/label lookup |
| `include_debug_crop_base64` | `false` normally | Enable only when saving or inspecting crop output |

## Result Fields To Use

Use top result fields directly:

- `results[0].card_id`
- `results[0].canonical_id`
- `results[0].set_id`
- `results[0].card_code`
- `results[0].language`
- `results[0].variant`
- `results[0].edition`
- `results[0].name`, `name_en`, `name_ja`
- `results[0].score`
- `results[0].snkr.product_id`
- `results[0].snkr.product_name`
- `results[0].snkr.url`
- `results[0].snkr.min_price`
- `results[0].snkr.min_price_format`

The skill intentionally does not add resolver metadata. If `results[0].snkr.product_id` is present, use it. If it is missing, report that the scanner did not return a SNKR ID for the top candidate.

## Market Report

Use this endpoint when the user asks for prices, the text report, or posters:

```bash
curl -X POST "https://renaissscan.zeabur.app/market-report?crop=true&crop_mode=tcgp_obb&fallback_to_original=true&top_k=5&include_posters=true" \
  -F "file=@/path/to/card.jpeg"
```

Important parameters:

| Parameter | Typical value | Notes |
| --- | --- | --- |
| `include_posters` | `true` | Generate TCGPro profile and market-data PNGs |
| `include_poster_base64` | `false` | Helpers should download generated PNGs to local files; enable base64 only if a client needs inline PNG payloads |
| `jpy_rate` | omit normally | Optional manual USD/JPY override. If omitted, the server fetches the live USD/JPY rate and converts SNKRDUNK JPY histories to USD. |

Important response fields:

- `recognition`: the recognition payload used for this report
- `snkr.product_id`: SNKRDUNK product ID used for history lookup
- `snkr.history_status`: status of the SNKRDUNK trading-history request
- `prices.source`: expected to be SNKRDUNK trading histories
- `prices.iqr_method`: outlier filter rule
- `prices.fx_rate.usd_jpy`: USD/JPY rate used for conversion
- `prices.fx_rate.source`: `https://open.er-api.com/v6/latest/USD`, `request_override`, or fallback source
- `prices.raw_A.latest_price_usd`
- `prices.raw_A.iqr_average_usd`
- `prices.raw_A.kept_count`, `total_count`, `outlier_count`
- `prices.psa_10.latest_price_usd`
- `prices.psa_10.iqr_average_usd`
- `prices.psa_10.kept_count`, `total_count`, `outlier_count`
- `markdown`: compact TCGPro Markdown report
- `files.markdown.url`
- `files.profile.url`
- `files.market_data.url`

The bundled `recognize_card.py report` command downloads these files by default and prints `local_files` paths. Final user-facing answers should attach/render the local Markdown and PNG files, not ask the user to open the temporary server URLs.

If production `/openapi.json` does not list `/market-report`, say production has not deployed the report/poster endpoint yet. Do not fall back to client-side SNKR scraping, PriceCharting scraping, or local Playwright poster rendering unless the user explicitly asks for a one-off local preview.

## Health Rules

Before relying on `tcgp_obb`, inspect `/health`:

- `available_indexes`: should show usable indexes, commonly `pokemon_en`, `pokemon_ja`, and `onepiece`.
- `device`: may be `cpu` on Zeabur; first requests can be slower.
- `tcgp_obb_model_exists=false`: the deployed local OBB file is missing. The service may still try a hub model or a fallback path, but this must be reported.
- `tcgp_obb_model_loaded=false`: not necessarily fatal before the first crop request, but mention it when diagnosing.

Do not hide crop fallback. Always inspect and report `crop.status` and `crop.fallback_used`.

## Multi-Card Detection

```bash
curl -X POST "https://renaissscan.zeabur.app/detect-cards?detector=tcgp_obb&max_cards=20&include_crop_base64=false" \
  -F "file=@/path/to/photo.jpeg"
```

For recognition of multiple cards:

```bash
curl -X POST "https://renaissscan.zeabur.app/recognize-cards?detector=tcgp_obb&max_cards=20&top_k=5" \
  -F "file=@/path/to/binder.jpeg"
```

## Browser CORS

Server-to-server calls from Codex or a backend are fine. A browser frontend on another origin needs Zeabur configuration such as:

```text
CARD_SCAN_CORS_ORIGINS=https://your-site.example
```

Use `*` only for temporary development testing.
