"""Unit and integration tests for scripts/validate_feed.py (stdlib unittest)."""

from __future__ import annotations

import copy
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

import validate_feed as vf  # noqa: E402


SAMPLE_COMPANIES = [
    {"company_id": "ionq", "name": "IonQ", "ticker": "IONQ"},
    {"company_id": "psiquantum", "name": "PsiQuantum", "ticker": None},
]


def _make_item(
    *,
    item_id: str = "a" * 20,
    company_ids: list[str] | None = None,
    headline: str = "IONQ 테스트 헤드라인",
    summary: str = "테스트 요약 본문입니다.",
    analysis: str | None = "테스트 분석 본문입니다.",
    importance: str = "high",
    sources: list[dict] | None = None,
) -> dict:
    return {
        "id": item_id,
        "company_ids": ["ionq"] if company_ids is None else company_ids,
        "headline": headline,
        "summary": summary,
        "analysis": analysis,
        "importance": importance,
        "sources": (
            [
                {
                    "title": "SEC: IonQ Form 8-K",
                    "url": "https://www.sec.gov/Archives/edgar/data/1824920/test.htm",
                    "published_date": "2026-12-27",
                }
            ]
            if sources is None
            else sources
        ),
    }


def _make_briefing(
    *,
    report_date: str = "2026-12-28",
    generated_at: str = "2026-12-28T06:00:00+09:00",
    window_start: str = "2026-12-27T06:00:00+09:00",
    window_end: str = "2026-12-28T06:00:00+09:00",
    status: str = "ready",
    checked_company_ids: list[str] | None = None,
    unavailable_company_ids: list[str] | None = None,
    items: list[dict] | None = None,
) -> dict:
    return {
        "report_date": report_date,
        "generated_at": generated_at,
        "window_start": window_start,
        "window_end": window_end,
        "status": status,
        "checked_company_ids": (
            ["ionq", "psiquantum"]
            if checked_company_ids is None
            else checked_company_ids
        ),
        "unavailable_company_ids": (
            [] if unavailable_company_ids is None else unavailable_company_ids
        ),
        "items": [_make_item()] if items is None else items,
    }


def _render_md(briefing: dict, *, include_sources: bool = True) -> str:
    label = vf.STATUS_TO_MARKDOWN_LABEL[briefing["status"]]
    lines = [
        f"# 양자주 아침 브리핑 · {briefing['report_date']}",
        "",
        f"작성: {briefing['generated_at']}",
        f"조사 구간: {briefing['window_start']} ~ {briefing['window_end']}",
        f"상태: {label}",
        "",
    ]
    if briefing["status"] == "partial":
        lines.append(
            "조사 미완료: " + ", ".join(briefing["unavailable_company_ids"])
        )
        lines.append("")
    lines.extend(
        [
            "| 분야 | 기업 | 관련 뉴스/내용 |",
            "|---|---|---|",
            "| 이온 트랩 | IONQ | 테스트 |",
            "| 광자 | PsiQuantum | 의미 있는 뉴스 없음 |",
        ]
    )
    for item in briefing["items"]:
        lines.extend(
            [
                "",
                f"## {item['headline']}",
                ", ".join(item["company_ids"]),
                "",
                str(item["summary"]),
                "",
                f"분석자의 해석: {item['analysis']}",
                "",
            ]
        )
        if include_sources:
            for src in item["sources"]:
                lines.append(
                    f"- 출처: [{src['title']}]({src['url']}) ({src['published_date']})"
                )
    return "\n".join(lines) + "\n"


def _write_repo(
    base: Path,
    archives: list[tuple[dict, str | None]],
    *,
    companies: list[dict] | None = None,
    last_attempt: dict | None = None,
    override_latest_briefing: dict | None = None,
    override_latest_md: str | None = None,
    schema_version: object = 1,
) -> Path:
    news_dir = base / "news"
    arch_json_dir = news_dir / "archive"
    arch_md_dir = news_dir / "reports" / "archive"
    arch_json_dir.mkdir(parents=True, exist_ok=True)
    arch_md_dir.mkdir(parents=True, exist_ok=True)

    for briefing, custom_md in archives:
        rdate = briefing["report_date"]
        (arch_json_dir / f"{rdate}.json").write_text(
            json.dumps(briefing, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        md_text = _render_md(briefing) if custom_md is None else custom_md
        (arch_md_dir / f"{rdate}.md").write_text(md_text, encoding="utf-8")

    latest_briefing = (
        copy.deepcopy(archives[-1][0]) if archives else None
    )
    if override_latest_briefing is not None:
        latest_briefing = override_latest_briefing

    if last_attempt is None and latest_briefing is not None:
        last_attempt = {
            "at": "2026-12-27T21:00:05.000000+00:00",
            "status": latest_briefing["status"],
            "reason": None,
        }

    latest_payload = {
        "schema_version": schema_version,
        "last_attempt": last_attempt,
        "companies": SAMPLE_COMPANIES if companies is None else companies,
        "briefing": latest_briefing,
    }
    (news_dir / "latest.json").write_text(
        json.dumps(latest_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    if archives:
        last_md = (
            _render_md(archives[-1][0])
            if archives[-1][1] is None
            else archives[-1][1]
        )
        if override_latest_md is not None:
            last_md = override_latest_md
        (news_dir / "reports" / "latest.md").write_text(last_md, encoding="utf-8")

    return base


class TestRealRepositoryFeed(unittest.TestCase):
    """Integration tests against the live read-only feed files in this repo."""

    def test_real_repository_passes_core_integrity_and_classifies_warnings(self) -> None:
        report = vf.validate_feed(REPO_ROOT)
        self.assertTrue(report.ok, f"Unexpected errors: {report.errors}")
        # Use lower bounds so daily feed publications do not break tests.
        self.assertGreaterEqual(report.archive_count, 68)
        self.assertGreaterEqual(report.item_count, 125)
        self.assertGreaterEqual(report.source_count, 162)

        warnings_by_code: dict[str, list[vf.Finding]] = {}
        for warning in report.warnings:
            warnings_by_code.setdefault(warning.code, []).append(warning)

        # Known historical operational anomalies must stay classified as warnings.
        self.assertIn("missing_archive_dates", warnings_by_code)
        missing_msg = warnings_by_code["missing_archive_dates"][0].message
        for missing_day in ("2026-11-22", "2026-11-23", "2026-12-24"):
            self.assertIn(missing_day, missing_msg)

        partial_paths = {w.path for w in warnings_by_code.get("partial_briefing", [])}
        for day in (
            "2026-11-10",
            "2026-11-11",
            "2026-11-12",
            "2026-11-13",
            "2026-11-14",
            "2026-11-15",
        ):
            self.assertIn(f"news/archive/{day}.json", partial_paths)

        overlap_paths = {w.path for w in warnings_by_code.get("window_overlap", [])}
        self.assertIn("news/archive/2026-11-11.json", overlap_paths)
        self.assertIn("news/archive/2026-11-12.json", overlap_paths)

        diff_paths = {
            w.path for w in warnings_by_code.get("generated_at_window_end_diff", [])
        }
        self.assertIn("news/archive/2026-12-15.json", diff_paths)

        self.assertIn("duplicate_source_url_across_days", warnings_by_code)


class TestValidatorSyntheticCases(unittest.TestCase):
    """Unit tests covering valid states, warning classification, and error detection."""

    def test_clean_valid_feed_has_zero_errors_and_zero_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            b1 = _make_briefing(
                report_date="2026-12-27",
                generated_at="2026-12-27T06:00:00+09:00",
                window_start="2026-12-26T06:00:00+09:00",
                window_end="2026-12-27T06:00:00+09:00",
                status="no_updates",
                items=[],
            )
            b2 = _make_briefing(
                report_date="2026-12-28",
                generated_at="2026-12-28T06:00:00+09:00",
                window_start="2026-12-27T06:00:00+09:00",
                window_end="2026-12-28T06:00:00+09:00",
                status="ready",
                items=[_make_item()],
            )
            _write_repo(Path(tmp), [(b1, None), (b2, None)])
            report = vf.validate_feed(Path(tmp))
            self.assertTrue(report.ok, report.errors)
            self.assertEqual(report.warnings, [])
            self.assertEqual(report.archive_count, 2)
            self.assertEqual(report.item_count, 1)
            self.assertEqual(report.source_count, 1)

    def test_bootstrap_null_briefing_without_archives_is_valid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _write_repo(Path(tmp), [], last_attempt=None)
            report = vf.validate_feed(Path(tmp))
            self.assertTrue(report.ok, report.errors)
            self.assertEqual(report.warnings, [])

    def test_generated_at_diff_from_window_end_is_warning_not_error(self) -> None:
        # Both generated_at > window_end and window_start <= generated_at < window_end
        # must be warnings, never errors.
        for gen_ts in ("2026-12-15T06:06:30+09:00", "2026-12-15T06:04:00+09:00"):
            with self.subTest(generated_at=gen_ts):
                with tempfile.TemporaryDirectory() as tmp:
                    b = _make_briefing(
                        report_date="2026-12-15",
                        generated_at=gen_ts,
                        window_start="2026-12-14T06:01:49+09:00",
                        window_end="2026-12-15T06:05:18+09:00",
                        items=[
                            _make_item(
                                sources=[
                                    {
                                        "title": "SEC 6-K",
                                        "url": "https://www.sec.gov/test-1215.htm",
                                        "published_date": "2026-12-14",
                                    }
                                ]
                            )
                        ],
                    )
                    _write_repo(Path(tmp), [(b, None)])
                    report = vf.validate_feed(Path(tmp))
                    self.assertTrue(report.ok, report.errors)
                    self.assertEqual(
                        [w.code for w in report.warnings],
                        ["generated_at_window_end_diff"],
                    )

    def test_generated_at_before_window_start_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            b = _make_briefing(
                report_date="2026-12-28",
                generated_at="2026-12-27T05:00:00+09:00",
                window_start="2026-12-27T06:00:00+09:00",
                window_end="2026-12-28T06:00:00+09:00",
            )
            _write_repo(Path(tmp), [(b, None)])
            report = vf.validate_feed(Path(tmp))
            self.assertIn("generated_before_window_start", {e.code for e in report.errors})

    def test_window_gap_and_last_attempt_mismatch_are_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            b1 = _make_briefing(
                report_date="2026-12-27",
                generated_at="2026-12-27T06:00:00+09:00",
                window_start="2026-12-26T06:00:00+09:00",
                window_end="2026-12-27T06:00:00+09:00",
                status="no_updates",
                items=[],
            )
            b2 = _make_briefing(
                report_date="2026-12-28",
                generated_at="2026-12-28T06:00:00+09:00",
                window_start="2026-12-27T08:00:00+09:00",  # 2h gap after b1 window_end
                window_end="2026-12-28T06:00:00+09:00",
                status="ready",
                items=[_make_item()],
            )
            _write_repo(
                Path(tmp),
                [(b1, None), (b2, None)],
                last_attempt={
                    "at": "2026-12-28T00:00:00+00:00",
                    "status": "failed",
                    "reason": "upstream timeout",
                },
            )
            report = vf.validate_feed(Path(tmp))
            self.assertTrue(report.ok, report.errors)
            self.assertEqual(
                {w.code for w in report.warnings},
                {"window_gap", "last_attempt_status_mismatch"},
            )

    def test_detects_duplicate_item_id_across_archives_and_duplicate_url_in_item(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dup_url = "https://www.sec.gov/Archives/edgar/data/1824920/dup.htm"
            b1 = _make_briefing(
                report_date="2026-12-27",
                generated_at="2026-12-27T06:00:00+09:00",
                window_start="2026-12-26T06:00:00+09:00",
                window_end="2026-12-27T06:00:00+09:00",
                items=[
                    _make_item(
                        item_id="b" * 20,
                        sources=[
                            {"title": "Doc 1", "url": dup_url, "published_date": "2026-12-26"},
                            {"title": "Doc 2", "url": dup_url, "published_date": "2026-12-26"},
                        ],
                    )
                ],
            )
            b2 = _make_briefing(
                report_date="2026-12-28",
                generated_at="2026-12-28T06:00:00+09:00",
                window_start="2026-12-27T06:00:00+09:00",
                window_end="2026-12-28T06:00:00+09:00",
                items=[_make_item(item_id="b" * 20)],
            )
            _write_repo(Path(tmp), [(b1, None), (b2, None)])
            report = vf.validate_feed(Path(tmp))
            codes = {e.code for e in report.errors}
            self.assertIn("duplicate_source_url_in_item", codes)
            self.assertIn("duplicate_item_id_across_archives", codes)

    def test_partial_missing_dates_overlap_and_url_reuse_are_warnings_not_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            shared_url = "https://www.gov.uk/government/news/quantum-example"
            b1 = _make_briefing(
                report_date="2026-11-10",
                generated_at="2026-11-10T06:00:00+09:00",
                window_start="2026-11-09T06:00:00+09:00",
                window_end="2026-11-10T06:00:00+09:00",
                status="partial",
                checked_company_ids=["ionq"],
                unavailable_company_ids=["psiquantum"],
                items=[
                    _make_item(
                        item_id="1" * 20,
                        sources=[
                            {
                                "title": "UK Gov Release",
                                "url": shared_url,
                                "published_date": "2026-11-10",
                            }
                        ],
                    )
                ],
            )
            # Skip 2026-11-11 (missing date) and overlap window_start back to 11-09
            b2 = _make_briefing(
                report_date="2026-11-12",
                generated_at="2026-11-12T06:00:00+09:00",
                window_start="2026-11-09T06:00:00+09:00",
                window_end="2026-11-12T06:00:00+09:00",
                status="ready",
                items=[
                    _make_item(
                        item_id="2" * 20,
                        sources=[
                            {
                                "title": "UK Gov Follow-up",
                                "url": shared_url,
                                "published_date": "2026-11-10",
                            }
                        ],
                    )
                ],
            )
            _write_repo(Path(tmp), [(b1, None), (b2, None)])
            report = vf.validate_feed(Path(tmp))
            self.assertTrue(report.ok, report.errors)
            codes = {w.code for w in report.warnings}
            self.assertEqual(
                codes,
                {
                    "missing_archive_dates",
                    "partial_briefing",
                    "window_overlap",
                    "duplicate_source_url_across_days",
                },
            )

    def test_detects_latest_briefing_and_report_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            b = _make_briefing()
            drifted = copy.deepcopy(b)
            drifted["status"] = "no_updates"
            drifted["items"] = []
            _write_repo(
                Path(tmp),
                [(b, None)],
                override_latest_briefing=drifted,
                override_latest_md="# mismatched\n",
            )
            report = vf.validate_feed(Path(tmp))
            codes = {e.code for e in report.errors}
            self.assertIn("latest_briefing_mismatch", codes)
            self.assertIn("latest_report_mismatch", codes)

    def test_detects_null_analysis_and_missing_markdown_source_regression(self) -> None:
        """Reproduces the 2026-12-15 first-commit defect (analysis: null, omitted MD URLs)."""
        with tempfile.TemporaryDirectory() as tmp:
            b = _make_briefing(items=[_make_item(analysis=None)])
            md_without_sources = _render_md(b, include_sources=False)
            _write_repo(Path(tmp), [(b, md_without_sources)])
            report = vf.validate_feed(Path(tmp))
            codes = {e.code for e in report.errors}
            self.assertIn("invalid_item_analysis", codes)
            self.assertIn("markdown_source_url_missing", codes)

    def test_detects_company_id_overlap_and_unchecked_item_company(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            b = _make_briefing(
                status="partial",
                checked_company_ids=["ionq", "psiquantum"],
                unavailable_company_ids=["psiquantum"],
                items=[_make_item(company_ids=["unknown-co"])],
            )
            _write_repo(Path(tmp), [(b, None)])
            report = vf.validate_feed(Path(tmp))
            codes = {e.code for e in report.errors}
            self.assertIn("company_ids_overlap", codes)
            self.assertIn("unknown_item_company_id", codes)

    def test_detects_invalid_dates_timestamps_and_source_urls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            b = _make_briefing(
                report_date="2026-12-28",
                generated_at="2026-12-28T06:00:00",  # missing timezone
                window_start="2026-12-28T07:00:00+09:00",
                window_end="2026-12-28T06:00:00+09:00",  # reversed window
                items=[
                    _make_item(
                        sources=[
                            {
                                "title": "Bad URL",
                                "url": "ftp://example.com/file",
                                "published_date": "2026-12-30",  # future date
                            }
                        ]
                    )
                ],
            )
            _write_repo(Path(tmp), [(b, None)])
            report = vf.validate_feed(Path(tmp))
            codes = {e.code for e in report.errors}
            self.assertIn("invalid_generated_at", codes)
            self.assertIn("invalid_window_range", codes)
            self.assertIn("invalid_source_url", codes)
            self.assertIn("future_source_published_date", codes)

    def test_detects_status_inconsistency_and_schema_version_bool(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            b = _make_briefing(status="no_updates", items=[_make_item()])
            _write_repo(Path(tmp), [(b, None)], schema_version=True)
            report = vf.validate_feed(Path(tmp))
            codes = {e.code for e in report.errors}
            self.assertIn("invalid_schema_version", codes)
            self.assertIn("status_items_mismatch", codes)

    def test_detects_archive_pair_mismatch_and_malformed_markdown_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            b = _make_briefing()
            broken_md = _render_md(b).replace(
                "| 이온 트랩 | IONQ | 테스트 |",
                "| 이온 트랩 | IONQ | 테스트 | 초과열 |",
            )
            _write_repo(Path(tmp), [(b, broken_md)])
            # Add an orphan JSON archive without Markdown counterpart
            orphan = _make_briefing(
                report_date="2026-12-26",
                generated_at="2026-12-26T06:00:00+09:00",
                window_start="2026-12-25T06:00:00+09:00",
                window_end="2026-12-26T06:00:00+09:00",
                status="no_updates",
                items=[],
            )
            (Path(tmp) / "news" / "archive" / "2026-12-26.json").write_text(
                json.dumps(orphan), encoding="utf-8"
            )
            report = vf.validate_feed(Path(tmp))
            codes = {e.code for e in report.errors}
            self.assertIn("archive_pair_mismatch", codes)
            self.assertIn("markdown_table_malformed", codes)

    def test_cli_exit_codes_and_json_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            b = _make_briefing(
                generated_at="2026-12-28T06:01:00+09:00",
                window_end="2026-12-28T06:00:00+09:00",
            )
            _write_repo(Path(tmp), [(b, None)])

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_default = vf.main(["--root", tmp, "--json"])
            self.assertEqual(rc_default, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["summary"]["error_count"], 0)
            self.assertEqual(payload["summary"]["warning_count"], 1)

            buf_strict = io.StringIO()
            with redirect_stdout(buf_strict):
                rc_strict = vf.main(["--root", tmp, "--strict-warnings"])
            self.assertEqual(rc_strict, 1)


if __name__ == "__main__":
    unittest.main()
