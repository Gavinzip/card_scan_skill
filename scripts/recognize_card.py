#!/usr/bin/env python3
"""Thin CLI for the Renaiss card scanner API."""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any


DEFAULT_API_BASE = os.environ.get("CARD_SCAN_API_BASE", "https://renaissscan.zeabur.app")


def bool_text(value: bool) -> str:
    return "true" if value else "false"


def clean_api_base(api_base: str) -> str:
    return api_base.rstrip("/")


def build_url(api_base: str, path: str, params: dict[str, Any] | None = None) -> str:
    url = f"{clean_api_base(api_base)}{path}"
    if params:
        encoded = urllib.parse.urlencode(
            {
                key: bool_text(value) if isinstance(value, bool) else value
                for key, value in params.items()
                if value is not None
            }
        )
        if encoded:
            url = f"{url}?{encoded}"
    return url


def request_json(
    method: str,
    url: str,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 120,
) -> dict[str, Any]:
    request = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise SystemExit(f"HTTP {exc.code} for {url}\n{detail}") from exc
    except urllib.error.URLError as exc:
        raise SystemExit(f"Could not reach {url}: {exc}") from exc

    try:
        payload = json.loads(data.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Response was not JSON from {url}") from exc
    if not isinstance(payload, dict):
        raise SystemExit(f"Expected JSON object from {url}")
    return payload


def multipart_file_body(field_name: str, file_path: Path) -> tuple[bytes, str]:
    boundary = f"----codex-card-scan-{uuid.uuid4().hex}"
    content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
    file_bytes = file_path.read_bytes()
    chunks = [
        f"--{boundary}\r\n".encode("utf-8"),
        (
            f'Content-Disposition: form-data; name="{field_name}"; '
            f'filename="{file_path.name}"\r\n'
        ).encode("utf-8"),
        f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"),
        file_bytes,
        b"\r\n",
        f"--{boundary}--\r\n".encode("utf-8"),
    ]
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def load_health(api_base: str) -> dict[str, Any]:
    return request_json("GET", build_url(api_base, "/health"))


def load_openapi_paths(api_base: str) -> set[str]:
    payload = request_json("GET", build_url(api_base, "/openapi.json"), timeout=30)
    paths = payload.get("paths")
    if not isinstance(paths, dict):
        return set()
    return set(paths.keys())


def health_warnings(health: dict[str, Any], crop_mode: str | None = None) -> list[str]:
    warnings: list[str] = []
    available = health.get("available_indexes") or {}
    missing_indexes = [
        name
        for name, info in available.items()
        if isinstance(info, dict)
        and not (info.get("exists") and info.get("summary") and info.get("faiss") and info.get("manifest"))
    ]
    if missing_indexes:
        warnings.append(f"incomplete indexes: {', '.join(sorted(missing_indexes))}")

    normalized_crop = (crop_mode or health.get("default_crop_mode") or "").strip().lower().replace("-", "_")
    if normalized_crop in {"tcgp_obb", "tcgp_yolo11n_obb", "1vcian"}:
        if health.get("tcgp_obb_model_exists") is False:
            warnings.append("tcgp_obb_model_exists=false; report any crop fallback explicitly")
        if health.get("tcgp_obb_model_loaded") is False:
            warnings.append("tcgp_obb_model_loaded=false; first request may load lazily or fail")
    return warnings


def extract_snkr(result: dict[str, Any]) -> dict[str, Any]:
    snkr = result.get("snkr")
    if isinstance(snkr, dict):
        return snkr
    return {}


def extract_snkr_product_id(result: dict[str, Any]) -> str:
    snkr = extract_snkr(result)
    value = snkr.get("product_id") or result.get("snkr_product_id")
    return str(value).strip() if value is not None else ""


def best_name(result: dict[str, Any]) -> str:
    for key in ("name", "name_en", "name_ja", "card_id", "canonical_id"):
        value = result.get(key)
        if value:
            return str(value)
    return "unknown card"


def compact(value: Any) -> str:
    if value is None or value == "":
        return "-"
    return str(value)


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def download_url_to_path(url: str, path: Path, timeout: float = 120) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            path.write_bytes(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise SystemExit(f"HTTP {exc.code} while downloading {url}\n{detail}") from exc
    except urllib.error.URLError as exc:
        raise SystemExit(f"Could not download {url}: {exc}") from exc


def report_output_dir(args: argparse.Namespace, payload: dict[str, Any]) -> Path:
    if args.output_dir:
        return Path(args.output_dir).expanduser().resolve()

    report_id = str(payload.get("report_id") or f"report_{uuid.uuid4().hex[:10]}")
    root = Path(os.environ.get("CARD_SCAN_OUTPUT_DIR", "card_scan_reports")).expanduser()
    if not root.is_absolute():
        root = Path.cwd() / root
    return (root / report_id).resolve()


def save_report_files(payload: dict[str, Any], output_dir: Path, timeout: float) -> dict[str, Path]:
    files = payload.get("files") if isinstance(payload.get("files"), dict) else {}
    local_files: dict[str, Path] = {}

    markdown_path = output_dir / "market_report.md"
    markdown = payload.get("markdown")
    if markdown:
        write_text(markdown_path, str(markdown))
        local_files["markdown"] = markdown_path
    else:
        markdown_file = files.get("markdown") if isinstance(files, dict) else {}
        markdown_url = markdown_file.get("url") if isinstance(markdown_file, dict) else None
        if markdown_url:
            download_url_to_path(str(markdown_url), markdown_path, timeout)
            local_files["markdown"] = markdown_path

    for key, filename in (("profile", "poster_profile.png"), ("market_data", "poster_market_data.png")):
        value = files.get(key) if isinstance(files, dict) else None
        if not isinstance(value, dict):
            continue
        path = output_dir / filename
        encoded = value.get("png_base64")
        if encoded:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(base64.b64decode(str(encoded)))
            local_files[key] = path
            continue
        url = value.get("url")
        if url:
            download_url_to_path(str(url), path, timeout)
            local_files[key] = path

    return local_files


def save_debug_crop(path: Path, payload: dict[str, Any]) -> None:
    encoded = ((payload.get("crop") or {}).get("debug_crop_jpeg_base64") or "").strip()
    if not encoded:
        raise SystemExit("No debug crop was returned. Use a crop mode that produced a crop.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(base64.b64decode(encoded))


def print_health(payload: dict[str, Any]) -> None:
    indexes = payload.get("available_indexes") or {}
    index_names = ", ".join(indexes.keys()) if isinstance(indexes, dict) else "-"
    print(f"ok: {payload.get('ok')}")
    print(f"version: {compact(payload.get('version'))}")
    print(f"device: {compact(payload.get('device'))}")
    print(f"default_crop_mode: {compact(payload.get('default_crop_mode'))}")
    print(f"default_card_detector: {compact(payload.get('default_card_detector'))}")
    print(f"tcgp_obb_model_exists: {payload.get('tcgp_obb_model_exists')}")
    print(f"tcgp_obb_model_loaded: {payload.get('tcgp_obb_model_loaded')}")
    print(f"indexes: {index_names}")
    warnings = health_warnings(payload)
    if warnings:
        print("warnings:")
        for item in warnings:
            print(f"- {item}")


def print_recognition_summary(payload: dict[str, Any], warnings: list[str]) -> None:
    crop = payload.get("crop") or {}
    timings = payload.get("timings") or {}
    results = payload.get("results") or []
    ai_analysis = payload.get("ai_analysis") or {}
    print(f"status: {compact(payload.get('status'))}")
    if payload.get("recognition_route"):
        print(f"recognition_route: {payload.get('recognition_route')}")
    print(f"crop_status: {compact(crop.get('status'))}")
    print(f"crop_fallback_used: {compact(crop.get('fallback_used'))}")
    if crop.get("detector"):
        print(f"crop_detector: {crop.get('detector')}")
    if timings.get("total_seconds") is not None:
        print(f"total_seconds: {float(timings['total_seconds']):.3f}")

    if warnings:
        print("warnings:")
        for item in warnings:
            print(f"- {item}")

    if not isinstance(results, list) or not results:
        print("top_snkr_product_id: missing")
        print("results: none")
        return

    top = results[0]
    snkr = extract_snkr(top)
    product_id = extract_snkr_product_id(top)
    print(f"top_card: {best_name(top)}")
    print(
        "top_identity: "
        f"set={compact(top.get('set_id'))} "
        f"number={compact(top.get('card_code'))} "
        f"language={compact(top.get('language'))} "
        f"variant={compact(top.get('variant'))} "
        f"edition={compact(top.get('edition'))}"
    )
    print(f"top_score: {compact(top.get('score'))}")
    print(f"top_snkr_product_id: {product_id or 'missing'}")
    if snkr.get("product_name"):
        print(f"top_snkr_product_name: {snkr.get('product_name')}")
    if snkr.get("url"):
        print(f"top_snkr_url: {snkr.get('url')}")
    price = snkr.get("min_price_format") or snkr.get("min_price")
    if price:
        print(f"top_snkr_price: {price}")
    if ai_analysis:
        print(f"ai_analysis_status: {compact(ai_analysis.get('status'))}")
        print(f"ai_recommendation_level: {compact(ai_analysis.get('recommendation_level'))}")
        if ai_analysis.get("summary"):
            print(f"ai_summary: {ai_analysis.get('summary')}")

    print("candidates:")
    for item in results[:5]:
        item_snkr = extract_snkr(item)
        item_product_id = extract_snkr_product_id(item) or "missing"
        score = item.get("score")
        score_text = f"{float(score):.5f}" if isinstance(score, (int, float)) else compact(score)
        print(
            "- "
            f"#{compact(item.get('rank'))} "
            f"{best_name(item)} | "
            f"{compact(item.get('set_id'))} {compact(item.get('card_code'))} | "
            f"{compact(item.get('language'))} | "
            f"score={score_text} | "
            f"snkr={item_product_id} | "
            f"{compact(item_snkr.get('match_status'))}"
        )


def print_detect_summary(payload: dict[str, Any], warnings: list[str]) -> None:
    cards = payload.get("cards") or []
    print(f"status: {compact(payload.get('status'))}")
    print(f"detector: {compact(payload.get('detector'))}")
    print(f"detections_total: {compact(payload.get('detections_total'))}")
    print(f"cards_returned: {len(cards) if isinstance(cards, list) else 0}")
    if warnings:
        print("warnings:")
        for item in warnings:
            print(f"- {item}")
    if isinstance(cards, list):
        for index, card in enumerate(cards, start=1):
            crop = card.get("crop") or {}
            print(
                "- "
                f"card={index} "
                f"confidence={compact(card.get('confidence'))} "
                f"rank={compact(card.get('confidence_rank'))} "
                f"crop={compact(crop.get('width'))}x{compact(crop.get('height'))}"
            )


def print_market_report_summary(
    payload: dict[str, Any],
    warnings: list[str],
    local_files: dict[str, Path] | None = None,
    *,
    print_server_urls: bool = False,
) -> None:
    recognition = payload.get("recognition") if isinstance(payload.get("recognition"), dict) else {}
    results = recognition.get("results") if isinstance(recognition.get("results"), list) else []
    top = results[0] if results and isinstance(results[0], dict) else {}
    snkr = payload.get("snkr") if isinstance(payload.get("snkr"), dict) else {}
    prices = payload.get("prices") if isinstance(payload.get("prices"), dict) else {}
    raw = prices.get("raw_A") if isinstance(prices.get("raw_A"), dict) else {}
    psa = prices.get("psa_10") if isinstance(prices.get("psa_10"), dict) else {}
    fx_rate = prices.get("fx_rate") if isinstance(prices.get("fx_rate"), dict) else {}
    files = payload.get("files") if isinstance(payload.get("files"), dict) else {}

    print(f"status: {compact(payload.get('status'))}")
    print(f"report_id: {compact(payload.get('report_id'))}")
    if warnings:
        print("warnings:")
        for item in warnings:
            print(f"- {item}")
    if payload.get("poster_error"):
        print(f"poster_error: {payload.get('poster_error')}")

    if top:
        print(f"top_card: {best_name(top)}")
        print(
            "top_identity: "
            f"set={compact(top.get('set_id'))} "
            f"number={compact(top.get('card_code'))} "
            f"language={compact(top.get('language'))} "
            f"variant={compact(top.get('variant'))} "
            f"edition={compact(top.get('edition'))}"
        )

    print(f"snkr_product_id: {compact(snkr.get('product_id'))}")
    if snkr.get("url"):
        print(f"snkr_url: {snkr.get('url')}")
    print(f"snkr_history_status: {compact(snkr.get('history_status'))}")

    def price_line(label: str, summary: dict[str, Any]) -> str:
        latest = summary.get("latest_price_usd", summary.get("latest_usd"))
        average = summary.get("iqr_average_usd", summary.get("average_usd"))
        return (
            f"{label}: "
            f"latest=${float(latest or 0):.2f} "
            f"iqr_avg=${float(average or 0):.2f} "
            f"kept={compact(summary.get('kept_count'))}/{compact(summary.get('total_count'))} "
            f"outliers={compact(summary.get('outlier_count', summary.get('dropped_count')))}"
        )

    print(price_line("raw_A", raw))
    print(price_line("psa_10", psa))
    if fx_rate:
        print(
            "fx_rate: "
            f"1 USD = {float(fx_rate.get('usd_jpy') or 0):.4f} JPY "
            f"source={compact(fx_rate.get('source'))} "
            f"status={compact(fx_rate.get('status'))}"
        )

    if local_files:
        print("local_files:")
        for key in ("markdown", "profile", "market_data"):
            path = local_files.get(key)
            if path:
                print(f"- {key}: {path}")

    if print_server_urls and files:
        print("server_files:")
        for key in ("markdown", "profile", "market_data"):
            value = files.get(key)
            if isinstance(value, dict):
                print(f"- {key}: {compact(value.get('url'))}")


def command_health(args: argparse.Namespace) -> None:
    payload = load_health(args.api_base)
    if args.raw_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print_health(payload)


def command_warmup(args: argparse.Namespace) -> None:
    payload = request_json("POST", build_url(args.api_base, "/warmup"), timeout=args.timeout)
    if args.raw_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"ok: {payload.get('ok')}")
        print(f"seconds: {compact(payload.get('seconds'))}")
        print(f"device: {compact(payload.get('device'))}")
        indexes = payload.get("indexes") or []
        if isinstance(indexes, list):
            print("indexes:")
            for item in indexes:
                print(f"- {compact(item.get('name'))}: {compact(item.get('records'))} records")


def command_recognize(args: argparse.Namespace) -> None:
    image_path = Path(args.image).expanduser().resolve()
    if not image_path.exists():
        raise SystemExit(f"Image not found: {image_path}")
    warnings: list[str] = []
    if not args.skip_health_check:
        health = load_health(args.api_base)
        warnings = health_warnings(health, args.crop_mode)

    include_debug = bool(args.include_debug_crop_base64 or args.debug_crop_out)
    params = {
        "crop": args.crop,
        "crop_mode": args.crop_mode,
        "fallback_to_original": args.fallback_to_original,
        "top_k": args.top_k,
        "per_index_top_k": args.per_index_top_k,
        "visual_rerank": args.visual_rerank,
        "card_code_ocr": args.card_code_ocr,
        "language_rerank": args.language_rerank,
        "language_ocr": args.language_ocr,
        "language_ocr_engine": args.language_ocr_engine,
        "slab_barcode_lookup": args.slab_barcode_lookup,
        "include_debug_crop_base64": include_debug,
        "ai_analysis": args.ai_analysis,
        "ai_analysis_provider": args.ai_analysis_provider,
        "ai_analysis_locale": args.ai_analysis_locale,
    }
    body, content_type = multipart_file_body("file", image_path)
    payload = request_json(
        "POST",
        build_url(args.api_base, "/recognize", params),
        body=body,
        headers={"Content-Type": content_type},
        timeout=args.timeout,
    )
    if args.json_out:
        write_json(Path(args.json_out).expanduser().resolve(), payload)
    if args.debug_crop_out:
        save_debug_crop(Path(args.debug_crop_out).expanduser().resolve(), payload)
    if args.raw_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print_recognition_summary(payload, warnings)


def command_detect(args: argparse.Namespace) -> None:
    image_path = Path(args.image).expanduser().resolve()
    if not image_path.exists():
        raise SystemExit(f"Image not found: {image_path}")
    warnings: list[str] = []
    if not args.skip_health_check:
        health = load_health(args.api_base)
        warnings = health_warnings(health, args.detector)

    params = {
        "detector": args.detector,
        "max_cards": args.max_cards,
        "confidence": args.confidence,
        "include_crop_base64": args.include_crop_base64,
    }
    body, content_type = multipart_file_body("file", image_path)
    payload = request_json(
        "POST",
        build_url(args.api_base, "/detect-cards", params),
        body=body,
        headers={"Content-Type": content_type},
        timeout=args.timeout,
    )
    if args.json_out:
        write_json(Path(args.json_out).expanduser().resolve(), payload)
    if args.raw_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print_detect_summary(payload, warnings)


def command_report(args: argparse.Namespace) -> None:
    image_path = Path(args.image).expanduser().resolve()
    if not image_path.exists():
        raise SystemExit(f"Image not found: {image_path}")

    warnings: list[str] = []
    if not args.skip_openapi_check:
        paths = load_openapi_paths(args.api_base)
        if "/market-report" not in paths:
            raise SystemExit(
                f"{clean_api_base(args.api_base)} does not expose /market-report yet. "
                "Use a deployed API base with /market-report or wait for production deployment."
            )
    if not args.skip_health_check:
        health = load_health(args.api_base)
        warnings = health_warnings(health, args.crop_mode)

    params = {
        "crop": args.crop,
        "crop_mode": args.crop_mode,
        "fallback_to_original": args.fallback_to_original,
        "top_k": args.top_k,
        "per_index_top_k": args.per_index_top_k,
        "language_rerank": args.language_rerank,
        "language_ocr": args.language_ocr,
        "language_ocr_engine": args.language_ocr_engine,
        "slab_barcode_lookup": args.slab_barcode_lookup,
        "include_posters": args.include_posters,
        "include_poster_base64": args.include_poster_base64,
        "jpy_rate": args.jpy_rate,
    }
    body, content_type = multipart_file_body("file", image_path)
    payload = request_json(
        "POST",
        build_url(args.api_base, "/market-report", params),
        body=body,
        headers={"Content-Type": content_type},
        timeout=args.timeout,
    )
    local_files: dict[str, Path] = {}
    if args.download_files:
        local_files = save_report_files(payload, report_output_dir(args, payload), args.timeout)
    if args.json_out:
        write_json(Path(args.json_out).expanduser().resolve(), payload)
    if args.markdown_out:
        write_text(Path(args.markdown_out).expanduser().resolve(), str(payload.get("markdown") or ""))
    if args.raw_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print_market_report_summary(
            payload,
            warnings,
            local_files,
            print_server_urls=args.print_server_urls,
        )


def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--api-base", default=DEFAULT_API_BASE, help="Scanner API base URL")
    parser.add_argument("--timeout", type=float, default=120, help="HTTP timeout in seconds")
    parser.add_argument("--raw-json", action="store_true", help="Print raw JSON response")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Call the Renaiss card scanner API.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    health = subparsers.add_parser("health", help="Check API health")
    add_common(health)
    health.set_defaults(func=command_health)

    warmup = subparsers.add_parser("warmup", help="Warm scanner models/indexes")
    add_common(warmup)
    warmup.set_defaults(func=command_warmup)

    recognize = subparsers.add_parser("recognize", help="Recognize one card image")
    add_common(recognize)
    recognize.add_argument("image", help="Path to image file")
    recognize.add_argument("--crop", action=argparse.BooleanOptionalAction, default=True)
    recognize.add_argument("--crop-mode", default="tcgp_obb")
    recognize.add_argument("--fallback-to-original", action=argparse.BooleanOptionalAction, default=True)
    recognize.add_argument("--top-k", type=int, default=5)
    recognize.add_argument("--per-index-top-k", type=int, default=5)
    recognize.add_argument("--visual-rerank", action=argparse.BooleanOptionalAction, default=False)
    recognize.add_argument("--card-code-ocr", action=argparse.BooleanOptionalAction, default=False)
    recognize.add_argument("--language-rerank", action=argparse.BooleanOptionalAction, default=True)
    recognize.add_argument("--language-ocr", action=argparse.BooleanOptionalAction, default=True)
    recognize.add_argument("--language-ocr-engine", default="rapidocr")
    recognize.add_argument("--slab-barcode-lookup", action=argparse.BooleanOptionalAction, default=True)
    recognize.add_argument("--ai-analysis", action=argparse.BooleanOptionalAction, default=False)
    recognize.add_argument("--ai-analysis-provider", default="")
    recognize.add_argument("--ai-analysis-locale", default="zh-TW")
    recognize.add_argument("--include-debug-crop-base64", action="store_true")
    recognize.add_argument("--debug-crop-out", help="Save debug crop JPEG to this path")
    recognize.add_argument("--json-out", help="Save raw JSON response to this path")
    recognize.add_argument("--skip-health-check", action="store_true")
    recognize.set_defaults(func=command_recognize)

    detect = subparsers.add_parser("detect", help="Detect card crops in one image")
    add_common(detect)
    detect.add_argument("image", help="Path to image file")
    detect.add_argument("--detector", default="tcgp_obb")
    detect.add_argument("--max-cards", type=int, default=20)
    detect.add_argument("--confidence", type=float, default=0.25)
    detect.add_argument("--include-crop-base64", action=argparse.BooleanOptionalAction, default=False)
    detect.add_argument("--json-out", help="Save raw JSON response to this path")
    detect.add_argument("--skip-health-check", action="store_true")
    detect.set_defaults(func=command_detect)

    report = subparsers.add_parser(
        "report",
        help="Generate a server-side market report and download Markdown/PNG files",
    )
    add_common(report)
    report.add_argument("image", help="Path to image file")
    report.add_argument("--crop", action=argparse.BooleanOptionalAction, default=True)
    report.add_argument("--crop-mode", default="tcgp_obb")
    report.add_argument("--fallback-to-original", action=argparse.BooleanOptionalAction, default=True)
    report.add_argument("--top-k", type=int, default=5)
    report.add_argument("--per-index-top-k", type=int, default=5)
    report.add_argument("--language-rerank", action=argparse.BooleanOptionalAction, default=True)
    report.add_argument("--language-ocr", action=argparse.BooleanOptionalAction, default=True)
    report.add_argument("--language-ocr-engine", default="rapidocr")
    report.add_argument("--slab-barcode-lookup", action=argparse.BooleanOptionalAction, default=True)
    report.add_argument("--include-posters", action=argparse.BooleanOptionalAction, default=True)
    report.add_argument("--include-poster-base64", action=argparse.BooleanOptionalAction, default=False)
    report.add_argument(
        "--jpy-rate",
        type=float,
        default=None,
        help="Optional manual USD/JPY override. Omit to let the server fetch live FX.",
    )
    report.add_argument(
        "--download-files",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Download Markdown and poster PNG files locally after report generation",
    )
    report.add_argument(
        "--output-dir",
        help="Directory for downloaded report files; defaults to ./card_scan_reports/<report_id>",
    )
    report.add_argument(
        "--print-server-urls",
        action="store_true",
        help="Also print temporary server file URLs for debugging",
    )
    report.add_argument("--json-out", help="Save raw JSON response to this path")
    report.add_argument("--markdown-out", help="Save Markdown report body to this path")
    report.add_argument("--skip-health-check", action="store_true")
    report.add_argument("--skip-openapi-check", action="store_true")
    report.set_defaults(func=command_report)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
