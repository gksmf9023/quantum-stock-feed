#!/usr/bin/env python3
"""Read-only integrity validator for the quantum-stock-feed repository.

Uses only the Python standard library, performs zero file writes, and makes
zero network requests. Core schema and consistency violations are reported as
errors (non-zero exit code); historical operational anomalies such as missing
calendar dates, partial briefings, overlapping re-collection windows, or
differences between ``generated_at`` and ``window_end`` are classified as
warnings.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re
import sys
from typing import Any
from urllib.parse import urlparse

EXPECTED_SCHEMA_VERSION = 1
ALLOWED_BRIEFING_STATUSES = frozenset({"ready", "no_updates", "partial"})
ALLOWED_IMPORTANCE_LEVELS = frozenset({"high", "normal", "low"})

STATUS_TO_MARKDOWN_LABEL = {
    "ready": "조사 완료",
    "no_updates": "중요한 신규 뉴스 없음",
    "partial": "일부 조사 미완료",
}

REQUIRED_LATEST_KEYS = frozenset(
    {"schema_version", "last_attempt", "companies", "briefing"}
)
REQUIRED_BRIEFING_KEYS = frozenset(
    {
        "report_date",
        "generated_at",
        "window_start",
        "window_end",
        "status",
        "checked_company_ids",
        "unavailable_company_ids",
        "items",
    }
)
REQUIRED_ITEM_KEYS = frozenset(
    {
        "id",
        "company_ids",
        "headline",
        "summary",
        "analysis",
        "importance",
        "sources",
    }
)
REQUIRED_SOURCE_KEYS = frozenset({"title", "url", "published_date"})

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HEX_ID_RE = re.compile(r"^[0-9a-f]{20}$")
UNESCAPED_PIPE_RE = re.compile(r"(?<!\\)\|")


@dataclass(frozen=True)
class Finding:
    severity: str  # "error" or "warning"
    code: str
    path: str
    message: str


@dataclass
class ValidationReport:
    root: str
    archive_count: int = 0
    item_count: int = 0
    source_count: int = 0
    errors: list[Finding] = field(default_factory=list)
    warnings: list[Finding] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return len(self.errors) == 0

    def add_error(self, code: str, path: str, message: str) -> None:
        self.errors.append(Finding("error", code, path, message))

    def add_warning(self, code: str, path: str, message: str) -> None:
        self.warnings.append(Finding("warning", code, path, message))

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": self.root,
            "ok": self.ok,
            "summary": {
                "archive_count": self.archive_count,
                "item_count": self.item_count,
                "source_count": self.source_count,
                "error_count": len(self.errors),
                "warning_count": len(self.warnings),
            },
            "errors": [asdict(f) for f in self.errors],
            "warnings": [asdict(f) for f in self.warnings],
        }


def _is_non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def parse_iso_date(value: Any) -> date | None:
    if not isinstance(value, str) or not ISO_DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def parse_iso_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or ("T" not in value and " " not in value):
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        return None
    return dt


def _rel_path(root: Path, target: Path) -> str:
    try:
        return target.relative_to(root).as_posix()
    except ValueError:
        return target.as_posix()


def _load_json_object(
    root: Path, path: Path, report: ValidationReport
) -> dict[str, Any] | None:
    rel = _rel_path(root, path)
    if not path.is_file():
        report.add_error("missing_file", rel, f"필수 파일이 존재하지 않습니다: {rel}")
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        report.add_error("read_error", rel, f"UTF-8 파일 읽기 실패: {exc}")
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        report.add_error("invalid_json", rel, f"JSON 파싱 오류: {exc}")
        return None
    if not isinstance(data, dict):
        report.add_error(
            "invalid_root_type", rel, "최상위 JSON 값은 객체(object)여야 합니다."
        )
        return None
    return data


def _validate_companies(
    companies: Any, rel: str, report: ValidationReport
) -> dict[str, dict[str, Any]]:
    company_map: dict[str, dict[str, Any]] = {}
    if not isinstance(companies, list) or not companies:
        report.add_error(
            "invalid_companies",
            rel,
            "'companies'는 비어 있지 않은 배열이어야 합니다.",
        )
        return company_map

    for idx, entry in enumerate(companies):
        if not isinstance(entry, dict):
            report.add_error(
                "invalid_company_entry",
                rel,
                f"companies[{idx}]는 객체여야 합니다.",
            )
            continue
        cid = entry.get("company_id")
        name = entry.get("name")
        ticker = entry.get("ticker")
        if not _is_non_empty_str(cid):
            report.add_error(
                "invalid_company_id",
                rel,
                f"companies[{idx}].company_id는 비어 있지 않은 문자열이어야 합니다.",
            )
            continue
        if cid in company_map:
            report.add_error(
                "duplicate_company_id",
                rel,
                f"companies에 중복된 company_id가 있습니다: {cid}",
            )
            continue
        if not _is_non_empty_str(name):
            report.add_error(
                "invalid_company_name",
                rel,
                f"companies[{idx}].name({cid})은 비어 있지 않은 문자열이어야 합니다.",
            )
        if ticker is not None and not _is_non_empty_str(ticker):
            report.add_error(
                "invalid_company_ticker",
                rel,
                f"companies[{idx}].ticker({cid})은 null 또는 비어 있지 않은 문자열이어야 합니다.",
            )
        company_map[cid] = entry
    return company_map


def _validate_last_attempt(
    last_attempt: Any, rel: str, report: ValidationReport
) -> dict[str, Any] | None:
    if last_attempt is None:
        return None
    if not isinstance(last_attempt, dict):
        report.add_error(
            "invalid_last_attempt",
            rel,
            "'last_attempt'는 null 또는 객체여야 합니다.",
        )
        return None

    for key in ("at", "status", "reason"):
        if key not in last_attempt:
            report.add_error(
                "missing_last_attempt_key",
                rel,
                f"last_attempt에 필수 키 '{key}'가 없습니다.",
            )

    if "at" in last_attempt and parse_iso_datetime(last_attempt["at"]) is None:
        report.add_error(
            "invalid_last_attempt_at",
            rel,
            "last_attempt.at은 타임존 오프셋을 포함한 ISO-8601 시각이어야 합니다.",
        )
    if "status" in last_attempt and not _is_non_empty_str(last_attempt["status"]):
        report.add_error(
            "invalid_last_attempt_status",
            rel,
            "last_attempt.status는 비어 있지 않은 문자열이어야 합니다.",
        )
    reason = last_attempt.get("reason")
    if reason is not None and not isinstance(reason, str):
        report.add_error(
            "invalid_last_attempt_reason",
            rel,
            "last_attempt.reason은 null 또는 문자열이어야 합니다.",
        )
    return last_attempt


def _validate_string_id_list(
    value: Any, field_name: str, rel: str, report: ValidationReport
) -> list[str] | None:
    if not isinstance(value, list):
        report.add_error(
            f"invalid_{field_name}",
            rel,
            f"'{field_name}'는 문자열 배열이어야 합니다.",
        )
        return None
    result: list[str] = []
    seen: set[str] = set()
    for idx, elem in enumerate(value):
        if not _is_non_empty_str(elem):
            report.add_error(
                f"invalid_{field_name}_item",
                rel,
                f"{field_name}[{idx}]는 비어 있지 않은 문자열이어야 합니다.",
            )
            continue
        if elem in seen:
            report.add_error(
                f"duplicate_{field_name}_item",
                rel,
                f"{field_name}에 중복 ID가 있습니다: {elem}",
            )
            continue
        seen.add(elem)
        result.append(elem)
    return result


def _validate_briefing(
    briefing: Any,
    rel: str,
    expected_date: str | None,
    master_company_ids: set[str],
    report: ValidationReport,
    *,
    seen_item_ids: dict[str, list[str]] | None = None,
    seen_source_urls: dict[str, list[str]] | None = None,
    count_stats: bool = True,
) -> tuple[date | None, datetime | None, datetime | None, datetime | None]:
    """Validate a briefing object and return (report_date, generated_at, window_start, window_end)."""
    if not isinstance(briefing, dict):
        report.add_error("invalid_briefing", rel, "briefing은 JSON 객체여야 합니다.")
        return None, None, None, None

    missing_keys = sorted(REQUIRED_BRIEFING_KEYS - set(briefing.keys()))
    if missing_keys:
        report.add_error(
            "missing_briefing_keys",
            rel,
            f"briefing에 필수 키가 누락되었습니다: {', '.join(missing_keys)}",
        )

    rdate_str = briefing.get("report_date")
    rdate = parse_iso_date(rdate_str)
    if rdate is None:
        report.add_error(
            "invalid_report_date",
            rel,
            f"report_date가 유효한 YYYY-MM-DD 형식이 아닙니다: {rdate_str!r}",
        )
    elif expected_date is not None and rdate_str != expected_date:
        report.add_error(
            "report_date_filename_mismatch",
            rel,
            f"report_date({rdate_str})가 파일명 날짜({expected_date})와 일치하지 않습니다.",
        )

    gen_at = parse_iso_datetime(briefing.get("generated_at"))
    win_start = parse_iso_datetime(briefing.get("window_start"))
    win_end = parse_iso_datetime(briefing.get("window_end"))

    if gen_at is None:
        report.add_error(
            "invalid_generated_at",
            rel,
            f"generated_at이 타임존 포함 ISO-8601 시각이 아닙니다: {briefing.get('generated_at')!r}",
        )
    if win_start is None:
        report.add_error(
            "invalid_window_start",
            rel,
            f"window_start가 타임존 포함 ISO-8601 시각이 아닙니다: {briefing.get('window_start')!r}",
        )
    if win_end is None:
        report.add_error(
            "invalid_window_end",
            rel,
            f"window_end가 타임존 포함 ISO-8601 시각이 아닙니다: {briefing.get('window_end')!r}",
        )

    if win_start is not None and win_end is not None and win_start >= win_end:
        report.add_error(
            "invalid_window_range",
            rel,
            f"window_start({briefing.get('window_start')})는 window_end({briefing.get('window_end')})보다 이전이어야 합니다.",
        )

    if gen_at is not None and win_start is not None and gen_at < win_start:
        report.add_error(
            "generated_before_window_start",
            rel,
            f"generated_at({briefing.get('generated_at')})이 window_start({briefing.get('window_start')})보다 이전입니다.",
        )

    # Do NOT enforce generated_at == window_end as an error; emit warning only.
    if gen_at is not None and win_end is not None and gen_at != win_end:
        diff_sec = (gen_at - win_end).total_seconds()
        report.add_warning(
            "generated_at_window_end_diff",
            rel,
            f"generated_at({briefing.get('generated_at')})과 window_end({briefing.get('window_end')})에 {diff_sec:+.0f}초 차이가 있습니다.",
        )

    status = briefing.get("status")
    if status not in ALLOWED_BRIEFING_STATUSES:
        report.add_error(
            "invalid_status",
            rel,
            f"허용되지 않은 status 값입니다: {status!r} (허용: {sorted(ALLOWED_BRIEFING_STATUSES)})",
        )

    checked_ids = _validate_string_id_list(
        briefing.get("checked_company_ids"), "checked_company_ids", rel, report
    )
    unavail_ids = _validate_string_id_list(
        briefing.get("unavailable_company_ids"), "unavailable_company_ids", rel, report
    )

    checked_set = set(checked_ids or [])
    unavail_set = set(unavail_ids or [])

    if checked_ids is not None and unavail_ids is not None:
        overlap = sorted(checked_set & unavail_set)
        if overlap:
            report.add_error(
                "company_ids_overlap",
                rel,
                f"checked_company_ids와 unavailable_company_ids에 중복 기업이 있습니다: {', '.join(overlap)}",
            )
        if master_company_ids:
            union = checked_set | unavail_set
            missing_cids = sorted(master_company_ids - union)
            unknown_cids = sorted(union - master_company_ids)
            if missing_cids or unknown_cids:
                details = []
                if missing_cids:
                    details.append(f"누락={missing_cids}")
                if unknown_cids:
                    details.append(f"미등록={unknown_cids}")
                report.add_error(
                    "company_ids_coverage_mismatch",
                    rel,
                    f"기업 ID 합집합이 latest.json companies와 일치하지 않습니다 ({'; '.join(details)}).",
                )

    items = briefing.get("items")
    if not isinstance(items, list):
        report.add_error("invalid_items", rel, "'items'는 배열이어야 합니다.")
        items = []

    if status == "no_updates":
        if items:
            report.add_error(
                "status_items_mismatch",
                rel,
                f"status가 'no_updates'이지만 items가 {len(items)}건 존재합니다.",
            )
        if unavail_set:
            report.add_error(
                "status_unavailable_mismatch",
                rel,
                "status가 'no_updates'이지만 unavailable_company_ids가 비어 있지 않습니다.",
            )
    elif status == "ready":
        if not items:
            report.add_error(
                "status_items_mismatch",
                rel,
                "status가 'ready'이지만 items가 비어 있습니다.",
            )
        if unavail_set:
            report.add_error(
                "status_unavailable_mismatch",
                rel,
                "status가 'ready'이지만 unavailable_company_ids가 비어 있지 않습니다.",
            )
    elif status == "partial":
        if not unavail_set:
            report.add_error(
                "status_unavailable_mismatch",
                rel,
                "status가 'partial'이지만 unavailable_company_ids가 비어 있습니다.",
            )
        else:
            report.add_warning(
                "partial_briefing",
                rel,
                f"일부 기업 조사 미완료(partial): {len(unavail_set)}개 ({', '.join(unavail_ids or [])})",
            )

    local_item_ids: set[str] = set()
    for idx, item in enumerate(items):
        if count_stats:
            report.item_count += 1
        if not isinstance(item, dict):
            report.add_error(
                "invalid_item_type", rel, f"items[{idx}]는 JSON 객체여야 합니다."
            )
            continue

        missing_item_keys = sorted(REQUIRED_ITEM_KEYS - set(item.keys()))
        if missing_item_keys:
            report.add_error(
                "missing_item_keys",
                rel,
                f"items[{idx}]에 필수 키가 누락되었습니다: {', '.join(missing_item_keys)}",
            )

        iid = item.get("id")
        if not _is_non_empty_str(iid):
            report.add_error(
                "invalid_item_id",
                rel,
                f"items[{idx}].id는 비어 있지 않은 문자열이어야 합니다.",
            )
        else:
            if iid in local_item_ids:
                report.add_error(
                    "duplicate_item_id",
                    rel,
                    f"동일 브리핑 내에 중복된 item.id가 있습니다: {iid}",
                )
            local_item_ids.add(iid)
            if not HEX_ID_RE.match(iid):
                report.add_warning(
                    "unusual_item_id_format",
                    rel,
                    f"items[{idx}].id({iid})가 기본 20자리 소문자 16진수 형식이 아닙니다.",
                )
            if seen_item_ids is not None:
                seen_item_ids[iid].append(rel)

        item_cids = _validate_string_id_list(
            item.get("company_ids"), f"items[{idx}].company_ids", rel, report
        )
        if item_cids is not None:
            if not item_cids:
                report.add_error(
                    "empty_item_company_ids",
                    rel,
                    f"items[{idx}].company_ids는 최소 1개 이상이어야 합니다.",
                )
            for cid in item_cids:
                if master_company_ids and cid not in master_company_ids:
                    report.add_error(
                        "unknown_item_company_id",
                        rel,
                        f"items[{idx}]의 company_id '{cid}'가 companies 마스터 목록에 없습니다.",
                    )
                elif checked_ids is not None and cid not in checked_set:
                    report.add_error(
                        "item_company_not_checked",
                        rel,
                        f"items[{idx}]의 company_id '{cid}'가 checked_company_ids에 없습니다.",
                    )

        for text_field in ("headline", "summary", "analysis"):
            if not _is_non_empty_str(item.get(text_field)):
                report.add_error(
                    f"invalid_item_{text_field}",
                    rel,
                    f"items[{idx}].{text_field}는 비어 있지 않은 문자열이어야 합니다.",
                )

        imp = item.get("importance")
        if imp not in ALLOWED_IMPORTANCE_LEVELS:
            report.add_error(
                "invalid_importance",
                rel,
                f"items[{idx}].importance가 허용 값이 아닙니다: {imp!r} (허용: {sorted(ALLOWED_IMPORTANCE_LEVELS)})",
            )

        sources = item.get("sources")
        if not isinstance(sources, list) or not sources:
            report.add_error(
                "empty_sources",
                rel,
                f"items[{idx}].sources는 비어 있지 않은 배열이어야 합니다.",
            )
            continue

        item_urls: set[str] = set()
        for sidx, src in enumerate(sources):
            if count_stats:
                report.source_count += 1
            if not isinstance(src, dict):
                report.add_error(
                    "invalid_source_type",
                    rel,
                    f"items[{idx}].sources[{sidx}]는 JSON 객체여야 합니다.",
                )
                continue

            missing_src_keys = sorted(REQUIRED_SOURCE_KEYS - set(src.keys()))
            if missing_src_keys:
                report.add_error(
                    "missing_source_keys",
                    rel,
                    f"items[{idx}].sources[{sidx}]에 필수 키가 누락되었습니다: {', '.join(missing_src_keys)}",
                )

            if not _is_non_empty_str(src.get("title")):
                report.add_error(
                    "invalid_source_title",
                    rel,
                    f"items[{idx}].sources[{sidx}].title은 비어 있지 않은 문자열이어야 합니다.",
                )

            url = src.get("url")
            if not _is_non_empty_str(url) or any(ch.isspace() for ch in url):
                report.add_error(
                    "invalid_source_url",
                    rel,
                    f"items[{idx}].sources[{sidx}].url이 올바른 URL 문자열이 아닙니다: {url!r}",
                )
            else:
                parsed = urlparse(url)
                if parsed.scheme not in ("http", "https") or not parsed.netloc:
                    report.add_error(
                        "invalid_source_url",
                        rel,
                        f"items[{idx}].sources[{sidx}].url은 http/https 절대 URL이어야 합니다: {url!r}",
                    )
                else:
                    if parsed.scheme != "https":
                        report.add_warning(
                            "non_https_source_url",
                            rel,
                            f"items[{idx}].sources[{sidx}].url이 HTTPS가 아닙니다: {url}",
                        )
                    if url in item_urls:
                        report.add_error(
                            "duplicate_source_url_in_item",
                            rel,
                            f"items[{idx}] 내부에 중복된 출처 URL이 있습니다: {url}",
                        )
                    item_urls.add(url)
                    if seen_source_urls is not None:
                        seen_source_urls[url].append(rel)

            pdate_str = src.get("published_date")
            pdate = parse_iso_date(pdate_str)
            if pdate is None:
                report.add_error(
                    "invalid_source_published_date",
                    rel,
                    f"items[{idx}].sources[{sidx}].published_date가 YYYY-MM-DD 형식이 아닙니다: {pdate_str!r}",
                )
            elif rdate is not None and pdate > rdate:
                report.add_error(
                    "future_source_published_date",
                    rel,
                    f"items[{idx}].sources[{sidx}].published_date({pdate_str})가 report_date({rdate_str})보다 미래입니다.",
                )

    return rdate, gen_at, win_start, win_end


def _validate_markdown_report(
    root: Path,
    md_path: Path,
    briefing: dict[str, Any],
    report: ValidationReport,
) -> str | None:
    rel = _rel_path(root, md_path)
    if not md_path.is_file():
        report.add_error("missing_file", rel, f"대응하는 마크다운 파일이 없습니다: {rel}")
        return None
    try:
        text = md_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        report.add_error("read_error", rel, f"마크다운 UTF-8 읽기 실패: {exc}")
        return None

    rdate = briefing.get("report_date")
    gen_at = briefing.get("generated_at")
    win_start = briefing.get("window_start")
    win_end = briefing.get("window_end")
    status = briefing.get("status")

    if isinstance(rdate, str) and f"# 양자주 아침 브리핑 · {rdate}" not in text:
        report.add_error(
            "markdown_header_mismatch",
            rel,
            f"마크다운 제목에 '# 양자주 아침 브리핑 · {rdate}'가 없습니다.",
        )
    if isinstance(gen_at, str) and f"작성: {gen_at}" not in text:
        report.add_error(
            "markdown_generated_at_mismatch",
            rel,
            f"마크다운에 '작성: {gen_at}' 행이 없습니다.",
        )
    if (
        isinstance(win_start, str)
        and isinstance(win_end, str)
        and f"조사 구간: {win_start} ~ {win_end}" not in text
    ):
        report.add_error(
            "markdown_window_mismatch",
            rel,
            f"마크다운에 '조사 구간: {win_start} ~ {win_end}' 행이 없습니다.",
        )

    expected_label = STATUS_TO_MARKDOWN_LABEL.get(status)
    if expected_label and f"상태: {expected_label}" not in text:
        report.add_error(
            "markdown_status_mismatch",
            rel,
            f"마크다운에 '상태: {expected_label}' 행이 없습니다.",
        )

    if status == "partial" and "조사 미완료:" not in text:
        report.add_error(
            "markdown_partial_missing_list",
            rel,
            "partial 상태 마크다운에 '조사 미완료:' 행이 없습니다.",
        )

    for lineno, line in enumerate(text.splitlines(), 1):
        if line.startswith("|") and line.endswith("|"):
            pipes = len(UNESCAPED_PIPE_RE.findall(line))
            if pipes != 4:
                report.add_error(
                    "markdown_table_malformed",
                    rel,
                    f"{lineno}행 마크다운 표 열 구분자(|) 개수가 올바르지 않습니다(기대 4, 실제 {pipes}).",
                )

    items = briefing.get("items")
    if isinstance(items, list):
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            hl = item.get("headline")
            if _is_non_empty_str(hl) and f"## {hl}" not in text:
                report.add_error(
                    "markdown_item_missing",
                    rel,
                    f"마크다운 본문에 items[{idx}] 헤드라인('## {hl}')이 없습니다.",
                )
            sources = item.get("sources")
            if isinstance(sources, list):
                for sidx, src in enumerate(sources):
                    if isinstance(src, dict) and _is_non_empty_str(src.get("url")):
                        if src["url"] not in text:
                            report.add_error(
                                "markdown_source_url_missing",
                                rel,
                                f"마크다운 본문에 items[{idx}].sources[{sidx}] URL이 누락되었습니다: {src['url']}",
                            )

    return text


def validate_feed(repo_root: Path) -> ValidationReport:
    """Validate the quantum-stock-feed repository at ``repo_root`` without side effects."""
    root = repo_root.resolve()
    report = ValidationReport(root=str(root))

    news_dir = root / "news"
    latest_json_path = news_dir / "latest.json"
    latest_md_path = news_dir / "reports" / "latest.md"
    archive_json_dir = news_dir / "archive"
    archive_md_dir = news_dir / "reports" / "archive"

    # 1. Validate latest.json
    latest_obj = _load_json_object(root, latest_json_path, report)
    master_company_ids: set[str] = set()
    latest_rel = _rel_path(root, latest_json_path)

    if latest_obj is not None:
        missing_top = sorted(REQUIRED_LATEST_KEYS - set(latest_obj.keys()))
        if missing_top:
            report.add_error(
                "missing_latest_keys",
                latest_rel,
                f"latest.json에 필수 최상위 키가 누락되었습니다: {', '.join(missing_top)}",
            )

        sv = latest_obj.get("schema_version")
        if not _is_strict_int(sv) or sv != EXPECTED_SCHEMA_VERSION:
            report.add_error(
                "invalid_schema_version",
                latest_rel,
                f"schema_version은 정수 {EXPECTED_SCHEMA_VERSION}이어야 합니다(실제: {sv!r}).",
            )

        last_attempt = _validate_last_attempt(
            latest_obj.get("last_attempt"), latest_rel, report
        )
        company_map = _validate_companies(
            latest_obj.get("companies"), latest_rel, report
        )
        master_company_ids = set(company_map.keys())
    else:
        last_attempt = None

    # 2. Discover archive files
    json_archives: dict[str, Path] = {}
    md_archives: dict[str, Path] = {}

    if archive_json_dir.is_dir():
        for path in sorted(archive_json_dir.glob("*.json")):
            if parse_iso_date(path.stem) is None:
                report.add_error(
                    "invalid_archive_filename",
                    _rel_path(root, path),
                    f"아카이브 JSON 파일명이 YYYY-MM-DD.json 형식이 아닙니다: {path.name}",
                )
            else:
                json_archives[path.stem] = path
    elif latest_obj is not None and latest_obj.get("briefing") is not None:
        report.add_error(
            "missing_directory",
            _rel_path(root, archive_json_dir),
            "news/archive 디렉터리가 존재하지 않습니다.",
        )

    if archive_md_dir.is_dir():
        for path in sorted(archive_md_dir.glob("*.md")):
            if parse_iso_date(path.stem) is None:
                report.add_error(
                    "invalid_archive_filename",
                    _rel_path(root, path),
                    f"아카이브 마크다운 파일명이 YYYY-MM-DD.md 형식이 아닙니다: {path.name}",
                )
            else:
                md_archives[path.stem] = path
    elif json_archives:
        report.add_error(
            "missing_directory",
            _rel_path(root, archive_md_dir),
            "news/reports/archive 디렉터리가 존재하지 않습니다.",
        )

    only_json = sorted(set(json_archives.keys()) - set(md_archives.keys()))
    only_md = sorted(set(md_archives.keys()) - set(json_archives.keys()))
    if only_json:
        report.add_error(
            "archive_pair_mismatch",
            "news/reports/archive",
            f"JSON 아카이브에 대응하는 마크다운 파일이 없습니다: {', '.join(only_json)}",
        )
    if only_md:
        report.add_error(
            "archive_pair_mismatch",
            "news/archive",
            f"마크다운 아카이브에 대응하는 JSON 파일이 없습니다: {', '.join(only_md)}",
        )

    # 3. Validate each archive JSON & MD in chronological order
    sorted_dates = sorted(json_archives.keys())
    report.archive_count = len(sorted_dates)

    if len(sorted_dates) >= 2:
        start_d = date.fromisoformat(sorted_dates[0])
        end_d = date.fromisoformat(sorted_dates[-1])
        expected_dates: list[str] = []
        cursor = start_d
        while cursor <= end_d:
            expected_dates.append(cursor.isoformat())
            cursor += timedelta(days=1)
        missing_dates = sorted(set(expected_dates) - set(sorted_dates))
        if missing_dates:
            report.add_warning(
                "missing_archive_dates",
                "news/archive",
                f"기간({sorted_dates[0]}~{sorted_dates[-1]}) 중 발행 누락일 {len(missing_dates)}건: {', '.join(missing_dates)}",
            )

    seen_item_ids: dict[str, list[str]] = defaultdict(list)
    seen_source_urls: dict[str, list[str]] = defaultdict(list)
    prev_date_str: str | None = None
    prev_win_end: datetime | None = None
    latest_archive_obj: dict[str, Any] | None = None
    latest_archive_md_text: str | None = None

    for date_str in sorted_dates:
        jf = json_archives[date_str]
        obj = _load_json_object(root, jf, report)
        if obj is None:
            continue

        _, _, win_start, win_end = _validate_briefing(
            obj,
            _rel_path(root, jf),
            expected_date=date_str,
            master_company_ids=master_company_ids,
            report=report,
            seen_item_ids=seen_item_ids,
            seen_source_urls=seen_source_urls,
            count_stats=True,
        )

        if prev_win_end is not None and win_start is not None:
            diff_sec = (win_start - prev_win_end).total_seconds()
            if diff_sec < 0:
                report.add_warning(
                    "window_overlap",
                    _rel_path(root, jf),
                    f"조사 구간 중복(재수집): {prev_date_str} -> {date_str} ({diff_sec / 3600:.2f}시간 중복)",
                )
            elif diff_sec > 0:
                report.add_warning(
                    "window_gap",
                    _rel_path(root, jf),
                    f"조사 구간 공백: {prev_date_str} -> {date_str} (+{diff_sec / 3600:.2f}시간 공백)",
                )

        if win_end is not None:
            prev_win_end = win_end
            prev_date_str = date_str

        md_text = None
        if date_str in md_archives:
            md_text = _validate_markdown_report(root, md_archives[date_str], obj, report)

        latest_archive_obj = obj
        latest_archive_md_text = md_text

    # 4. Cross-archive duplicate checks
    for iid, paths in sorted(seen_item_ids.items()):
        if len(paths) > 1:
            report.add_error(
                "duplicate_item_id_across_archives",
                paths[-1],
                f"서로 다른 아카이브에서 동일한 item.id({iid})가 발견되었습니다: {', '.join(paths)}",
            )

    for url, paths in sorted(seen_source_urls.items()):
        unique_paths = sorted(set(paths))
        if len(unique_paths) > 1:
            report.add_warning(
                "duplicate_source_url_across_days",
                unique_paths[-1],
                f"서로 다른 날짜에서 동일 출처 URL이 재사용되었습니다({', '.join(unique_paths)}): {url}",
            )

    # 5. Consistency between latest files and latest archives
    if latest_obj is not None:
        latest_briefing = latest_obj.get("briefing")
        if sorted_dates:
            if latest_briefing is None:
                report.add_error(
                    "latest_briefing_null",
                    latest_rel,
                    "아카이브가 존재하지만 latest.json의 briefing이 null입니다.",
                )
            elif latest_archive_obj is not None and latest_briefing != latest_archive_obj:
                report.add_error(
                    "latest_briefing_mismatch",
                    latest_rel,
                    f"latest.json의 briefing이 최신 아카이브(news/archive/{sorted_dates[-1]}.json)와 일치하지 않습니다.",
                )
            elif latest_archive_obj is None:
                _validate_briefing(
                    latest_briefing,
                    latest_rel,
                    expected_date=None,
                    master_company_ids=master_company_ids,
                    report=report,
                    count_stats=False,
                )

            if latest_md_path.is_file():
                try:
                    latest_md_text = latest_md_path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError) as exc:
                    report.add_error(
                        "read_error",
                        _rel_path(root, latest_md_path),
                        f"latest.md UTF-8 읽기 실패: {exc}",
                    )
                else:
                    if (
                        latest_archive_md_text is not None
                        and latest_md_text != latest_archive_md_text
                    ):
                        report.add_error(
                            "latest_report_mismatch",
                            _rel_path(root, latest_md_path),
                            f"news/reports/latest.md가 최신 아카이브(news/reports/archive/{sorted_dates[-1]}.md)와 일치하지 않습니다.",
                        )
            else:
                report.add_error(
                    "missing_file",
                    _rel_path(root, latest_md_path),
                    "아카이브가 존재하지만 news/reports/latest.md가 없습니다.",
                )
        elif latest_briefing is not None:
            _validate_briefing(
                latest_briefing,
                latest_rel,
                expected_date=None,
                master_company_ids=master_company_ids,
                report=report,
                count_stats=False,
            )

        if (
            isinstance(last_attempt, dict)
            and isinstance(latest_briefing, dict)
            and _is_non_empty_str(last_attempt.get("status"))
            and _is_non_empty_str(latest_briefing.get("status"))
            and last_attempt["status"] != latest_briefing["status"]
        ):
            report.add_warning(
                "last_attempt_status_mismatch",
                latest_rel,
                f"last_attempt.status({last_attempt['status']})와 briefing.status({latest_briefing['status']})가 다릅니다.",
            )

    return report


def format_text_report(report: ValidationReport) -> str:
    lines = [
        f"Feed Validation Report: {report.root}",
        (
            f"Archives: {report.archive_count} | Items: {report.item_count} | "
            f"Sources: {report.source_count} | Errors: {len(report.errors)} | "
            f"Warnings: {len(report.warnings)}"
        ),
    ]
    if report.errors:
        lines.append("\n[ERRORS]")
        for f in report.errors:
            lines.append(f"  - [{f.code}] {f.path}: {f.message}")
    if report.warnings:
        lines.append("\n[WARNINGS]")
        for f in report.warnings:
            lines.append(f"  - [{f.code}] {f.path}: {f.message}")
    lines.append(f"\nResult: {'PASS' if report.ok else 'FAIL'}")
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only validator for quantum-stock-feed JSON and Markdown archives."
        )
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="저장소 루트 경로 (기본값: 스크립트 상위 디렉터리)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="검증 결과를 JSON 형식으로 출력",
    )
    parser.add_argument(
        "--strict-warnings",
        action="store_true",
        help="경고(warning)가 1건 이상 있으면 비정상 종료 코드(1) 반환",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    report = validate_feed(args.root)
    if args.as_json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(format_text_report(report))

    if not report.ok:
        return 1
    if args.strict_warnings and report.warnings:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
