from __future__ import annotations

from mtpdflogo.application.queue_state import (
    blocked_start_message,
    queue_summary_text,
    readiness_message,
    stamp_report_text,
    status_message,
)
from mtpdflogo.domain.models import StampReport


def test_readiness_message_is_actionable() -> None:
    assert readiness_message("missing_overlay", output_ready=False) == "เพิ่ม Text หรือ Logo ก่อนเริ่ม"
    assert readiness_message("invalid_page_filter", output_ready=False) == (
        "แก้เงื่อนไข Search/Regex ก่อนเริ่ม"
    )
    assert readiness_message("invalid_rules", output_ready=False) == (
        "แก้ Rules/Conditions ก่อนเริ่ม"
    )
    assert readiness_message("ready", output_ready=True) == "พร้อมเริ่ม"
    assert blocked_start_message("missing_overlay") == "เริ่มไม่ได้: เพิ่ม Text หรือ Logo ก่อนเริ่ม"
    assert blocked_start_message("ready") == "พร้อมเริ่ม Batch"


def test_queue_summary_text_includes_status_workers_and_blocker() -> None:
    summary = queue_summary_text(
        total=3,
        statuses={"Pending": 2, "Failed": 1},
        output_ready=False,
        workers=4,
        readiness_reason="missing_overlay",
    )

    assert "3 ไฟล์ใน queue" in summary
    assert "ล้มเหลว: 1" in summary
    assert "รอทำ: 2" in summary
    assert "Workers: 4" in summary
    assert "เพิ่ม Text หรือ Logo ก่อนเริ่ม" in summary


def test_queue_summary_text_handles_empty_queue() -> None:
    assert (
        queue_summary_text(
            total=0,
            statuses={},
            output_ready=False,
            workers=1,
            readiness_reason="missing_jobs",
        )
        == "ยังไม่มีไฟล์ใน queue"
    )


def test_status_message_translates_known_queue_states() -> None:
    assert status_message("Processing") == "กำลังทำ"
    assert status_message("Completed") == "สำเร็จ"
    assert status_message("custom") == "custom"


def test_stamp_report_text_names_unstamped_pages() -> None:
    assert stamp_report_text(StampReport(3)) == "ประทับครบ 3 หน้า"
    assert "ไม่ได้ประทับเลย" in stamp_report_text(StampReport(2, (1, 2)))
    partial = stamp_report_text(StampReport(10, (1, 2, 3, 7)))
    assert "6/10" in partial
    assert partial.endswith("1-3, 7")


def test_stamp_report_text_warns_about_scans_and_damaged_files() -> None:
    text = stamp_report_text(StampReport(4, (), (2, 3), True))

    assert text.startswith("ประทับครบ 4 หน้า")
    assert "อ่านข้อความไม่ได้: 2-3" in text and "เสียหาย" in text
