"""Headless queue status helpers for the batch workspace."""

from mtpdflogo.domain.models import StampReport

READINESS_MESSAGES = {
    "ready": "พร้อมเริ่ม",
    "running": "กำลังประมวลผล",
    "missing_jobs": "ยังไม่มีไฟล์ใน queue",
    "invalid_page_filter": "แก้เงื่อนไข Search/Regex ก่อนเริ่ม",
    "invalid_rules": "แก้ Rules/Conditions ก่อนเริ่ม",
    "missing_overlay": "เพิ่ม Text หรือ Logo ก่อนเริ่ม",
    "missing_output": "เลือก Output Folder ก่อนเริ่ม",
}

STATUS_MESSAGES = {
    "Pending": "รอทำ",
    "Processing": "กำลังทำ",
    "Completed": "สำเร็จ",
    "Failed": "ล้มเหลว",
    "Cancelled": "ยกเลิก",
    "Stopping": "กำลังหยุด",
}


def queue_summary_text(
    *,
    total: int,
    statuses: dict[str, int],
    output_ready: bool,
    workers: int,
    readiness_reason: str,
    detail: str | None = None,
) -> str:
    """Return a concise user-facing queue summary."""
    if total == 0:
        return "ยังไม่มีไฟล์ใน queue"
    status_text = ", ".join(
        f"{status_message(name)}: {count}" for name, count in sorted(statuses.items())
    )
    ready_text = (
        detail
        if detail and not output_ready
        else readiness_message(readiness_reason, output_ready=output_ready)
    )
    return f"{total} ไฟล์ใน queue | {status_text} | Workers: {workers} | {ready_text}"


def readiness_message(reason: str, *, output_ready: bool) -> str:
    if output_ready:
        return READINESS_MESSAGES["ready"]
    return READINESS_MESSAGES.get(reason, "รอข้อมูลให้ครบก่อนเริ่ม")


def blocked_start_message(reason: str) -> str:
    message = READINESS_MESSAGES.get(reason, "ตรวจข้อมูลใน Batch Workspace ให้ครบ")
    if reason == "ready":
        return "พร้อมเริ่ม Batch"
    return f"เริ่มไม่ได้: {message}"


def stamp_report_text(report: StampReport) -> str:
    """Describe which pages were stamped, as evidence for the results table."""
    notes = [_stamped_pages_text(report)]
    if report.unreadable_pages:
        notes.append(
            f"หน้าสแกนที่อ่านข้อความไม่ได้: {_compact_pages(report.unreadable_pages)} "
            "โปรดตรวจว่าประทับถูกหน้า"
        )
    if report.repaired:
        notes.append("ไฟล์ต้นฉบับเสียหาย เนื้อหาบางหน้าอาจหาย โปรดเทียบกับต้นฉบับ")
    return " | ".join(notes)


def _stamped_pages_text(report: StampReport) -> str:
    if not report.unstamped_pages:
        return f"ประทับครบ {report.total_pages} หน้า"
    if not report.stamped_pages:
        return f"ไม่ได้ประทับเลย (0/{report.total_pages} หน้า) — ตรวจเงื่อนไขหน้าหรือคำค้น"
    return (
        f"ประทับ {report.stamped_pages}/{report.total_pages} หน้า — "
        f"ไม่ได้ประทับหน้า {_compact_pages(report.unstamped_pages)}"
    )


def _compact_pages(pages: tuple[int, ...]) -> str:
    ranges: list[list[int]] = []
    for page in pages:
        if ranges and page == ranges[-1][1] + 1:
            ranges[-1][1] = page
        else:
            ranges.append([page, page])
    return ", ".join(str(low) if low == high else f"{low}-{high}" for low, high in ranges)


def status_message(status: str) -> str:
    return STATUS_MESSAGES.get(status, status)
