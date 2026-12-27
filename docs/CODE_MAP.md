# MTPDFLogo — แผนที่โค้ด

สำรวจเมื่อ 2026-12-15 ปรับปรุง 2026-12-16 บน branch `codex/compound-rule-conditions` (รวมการแก้ที่ยังไม่ commit)

เอกสารนี้บอกว่า **โค้ดอยู่ตรงไหนและทำงานต่อกันอย่างไร** ส่วนข้อกำหนดว่าโปรแกรมต้องทำอะไร ดูที่ [SSOT.md](SSOT.md)

## ภาพรวม

โปรแกรม desktop (PySide6) สำหรับวางข้อความและ Logo ลงบน PDF/รูปภาพทีละหลายไฟล์ โค้ดอยู่ใน `app/mtpdflogo/` ประมาณ 7,600 บรรทัด และกว่าครึ่งอยู่ใน `main_window.py` ไฟล์เดียว

```mermaid
flowchart TD
    UI["presentation<br/>หน้าจอ Qt"] --> APP["application<br/>กฎ, ตรวจก่อนเริ่ม, คิวงาน"]
    UI --> CFG["config<br/>อ่าน/เขียน TOML"]
    UI --> INF["infrastructure<br/>วาดลง PDF และรูป"]
    APP <--> INF
    APP --> CFG
    APP --> DOM["domain<br/>โครงสร้างข้อมูล"]
    INF --> DOM
    CFG --> DOM
```

มีแค่ `presentation/` (และ `__main__.py`) ที่ใช้ Qt ส่วนอื่นทดสอบได้โดยไม่เปิดหน้าจอ

`application` กับ `infrastructure` import กันสองทาง: `export_engine` เรียก `overlay_service` แต่ `overlay_service` ก็เรียก `positioning`, `page_ranges` และ `rule_pipeline` ระวัง circular import เวลาเพิ่ม import ใหม่

## อยากแก้เรื่องนี้ ไปที่ไหน

| เรื่อง | จุดเริ่ม |
|---|---|
| ปุ่ม "เริ่ม Batch" กดไม่ได้ | `MainWindow._refresh_batch_readiness` → `export_policy.evaluate_batch_readiness` |
| ข้อความบอกเหตุผลที่เริ่มไม่ได้ | `queue_state.READINESS_MESSAGES` |
| กล่องเตือนหลังกดเริ่ม | `export_policy.preflight_batch_export` |
| ตำแหน่งบนหน้า (9 จุด, %, มม.) | `positioning.resolve_overlay_top_left` (ใช้ร่วมกันทั้ง Preview และ Export) |
| วาดข้อความ/Logo ลง PDF | `infrastructure/pdf/overlay_service.py` |
| วาดลงรูปภาพ | `infrastructure/image_overlay_service.py` |
| ภาพ Preview | `MainWindow._refresh_preview`, `_draw_preview_overlays` |
| เงื่อนไข if/elif/else | `rule_pipeline.evaluate_rule_group` |
| ตรวจว่ากฎครบหรือไม่ | `rule_pipeline.validate_rule_groups`, `blocking_rule_issues` |
| ค้นคำ/Regex แบบเดิม | `overlay_service.PageTextRule`, `page_search.py` |
| เลือกหน้า, หน้าสุดท้าย, ยกเว้นหน้า | `page_ranges.parse_page_ranges`, `PageRangeCombo` |
| คำไทยเพี้ยน, วิธีนับคำ | `text_matching.normalize_text`, `count_words` |
| หาคำใกล้เคียงให้ผู้ใช้ยืนยัน | `MainWindow._choose_near_words` → `near_matches.NearMatchScan` → `NearWordsDialog` |
| AI ช่วยดูคำใกล้เคียง | `NearWordsDialog._ask_ai` → `word_judge.parse_judgements` |
| ตั้งค่า OpenRouter (AI), เลือกโมเดล | `MainWindow._open_ai_settings` → `AiSettingsDialog` |
| AI ช่วยตั้งเงื่อนไข | `RuleAssistantDialog` → `rule_assistant.parse_proposal` → `MainWindow._apply_rule_proposal` |
| ชื่อไฟล์และโฟลเดอร์ปลายทาง | `batch.build_jobs` |
| ข้ามไฟล์ที่ประทับแล้ว | `batch.is_stamped_output`, `MainWindow._confirm_stamped_sources` |
| รายงานหน้าที่ไม่ได้ประทับ | `models.StampReport` → `queue_state.stamp_report_text` |
| ทำหลายไฟล์พร้อมกัน, ยกเลิก | `export_engine.ExportEngine` |
| ข้ามไฟล์ที่ทำเสร็จแล้ว | `export_policy.settings_fingerprint`, `is_resume_match` และ `ExportEngine.run` |
| เปิดงานเดิม, ชื่อชุดบนหัวหน้าต่าง, เตือนยังไม่บันทึก | `MainWindow.open_startup_settings`, `_apply_job_options`, `_settings_modified`, `_may_discard_settings` |
| โฟลเดอร์ที่เก็บในไฟล์ Settings | `config/job_options.py` |
| ค่าอัตโนมัติในข้อความ (วันที่ เลขหน้า เลขรัน) | `application/text_tokens.py`, `MainWindow._fill_preview_text` |
| เก็บและหารูป Logo ของชุด Settings | `config/logo_files.py` |
| ลากไฟล์มาวาง | `MainWindow.dropEvent` → `_open_dropped` |
| ล้อเมาส์เปลี่ยนค่าเอง | `presentation/wheel_guard.py` |
| บันทึก/โหลด Settings | `config/overlay_preset.py` (แบบเดิม), `config/rule_preset.py` (มี Rule Group) |
| โฟลเดอร์ล่าสุด, ขนาดหน้าต่าง | `config/preferences.py` |
| ค่าเริ่มต้นของโปรแกรม | `config/app.toml` อ่านโดย `config/loader.py` |

## เส้นทางการทำงานหลัก

### 1. จากเลือกไฟล์จนปุ่มเริ่มกดได้

1. `_select_input_files` หรือ `_load_input_folder_files` หาไฟล์ แล้ว `_destination_for` คำนวณปลายทาง
2. `_populate_queue` ใส่ไฟล์ลงตาราง **ตารางคิวคือแหล่งข้อมูลของงาน**: `_queue_jobs_from_table` อ่านงานกลับจากตารางทุกครั้ง
3. `_append_overlay` หรือ `_load_overlay_settings_file` ใส่ข้อความ/Logo
4. `_refresh_batch_readiness` ตัดสินตามลำดับ: กำลังทำงาน → ไม่มีงาน → กฎผิด → ตัวกรองหน้าผิด → ไม่มี Overlay → พร้อม

**ข้อควรจำ:** โค้ดที่เปลี่ยนไฟล์ เนื้อหา Overlay หรือกฎ ต้องทำให้ `_refresh_batch_readiness` ถูกเรียก ถ้าลืม ปุ่มจะล็อกค้าง สำหรับเนื้อหา Overlay ให้เรียกผ่าน `_overlay_content_changed`

### 2. จากกดเริ่มจนได้ไฟล์

```mermaid
sequenceDiagram
    participant W as MainWindow
    participant P as export_policy
    participant Q as ExportWorker (QThread)
    participant E as ExportEngine
    participant C as process ลูก
    W->>P: preflight_batch_export
    P-->>W: ผ่าน หรือเหตุผลที่ไม่ผ่าน
    W->>Q: เริ่ม thread
    Q->>E: run()
    E->>E: ข้ามไฟล์ที่เสร็จแล้วตาม manifest
    E->>C: process_file_job ต่อหนึ่งไฟล์
    C-->>E: ความคืบหน้าทีละหน้า
    E-->>W: callback แปลงเป็น Qt signal
    C->>C: เขียนไฟล์ชั่วคราวแล้วแทนที่
    W->>W: _export_finished, _export_thread_finished
```

- ขนานกันระดับไฟล์ ในไฟล์เดียวทำทีละหน้า
- ใช้ `spawn` จึงต้องส่งเฉพาะข้อมูลที่ pickle ได้ให้ process ลูก และสคริปต์ที่เรียก engine ต้องมี `if __name__ == "__main__":`
- สถานะงานเก็บที่ `.mtpdflogo-batch-status.json` ในโฟลเดอร์ปลายทาง
- หน้าจอถือว่ายังทำงานอยู่จน thread ถูกเก็บกวาด (`_export_busy`) ไม่ใช่แค่ได้ signal เสร็จ

### 3. การเลือก Overlay ของแต่ละหน้า

| | โหมดเดิม | โหมด Rule Group |
|---|---|---|
| ใช้เมื่อ | `_rule_groups` ว่าง | มีอย่างน้อยหนึ่ง Group |
| Overlay มาจาก | `_legacy_overlays` ชุดเดียว | Branch ที่ตรงเงื่อนไขของแต่ละ Group |
| ตัวกรอง | `PageTextRule` | `rule_pipeline.resolve_page_overlays` |
| ส่งเข้า engine | `_to_specs()` | `_rule_models(export_only=True)` |

`_overlays` ชี้ไปยังชุดที่กำลังแก้อยู่ ซึ่งสลับตาม Branch ที่เลือก **อย่าใช้ `_overlays` แทน "Overlay ทั้งหมด"** ให้ใช้ `_enabled_rule_overlays()`

ใน Group หนึ่ง Branch แรกที่ตรงจะชนะ ถ้าไม่มีจึงใช้ Else จากนั้นรวมผลของทุก Group แล้วเรียงตาม `z_index` รูปภาพไม่มี text layer จึงถูกประเมินเป็นหน้า 1 ที่ข้อความว่าง

### 4. ข้อมูล Overlay เปลี่ยนรูปอย่างไร

`TOML` ↔ `dict` ในหน้าจอ → `PdfOverlaySpec` (ผ่าน `overlay_mapper.overlays_to_specs`) → ภาพบนหน้า

ถ้าเพิ่มคุณสมบัติใหม่ให้ Overlay ต้องไล่แก้ให้ครบ:

1. `MainWindow._append_overlay` (ค่าเริ่มต้น) และ `_property_changed` / `_select_overlay` (ช่องแก้ไข)
2. `overlay_preset.py` **และ** `rule_preset.py` ทั้งบันทึกและโหลด
3. `PdfOverlaySpec` และ `overlays_to_specs`
4. `export_policy.settings_fingerprint` **และ** `_rule_overlay_payload` ถ้าลืม โปรแกรมจะข้ามไฟล์ทั้งที่ค่าเปลี่ยนแล้ว
5. ตัววาด PDF, ตัววาดรูปภาพ และ Preview

ถ้าแก้ตัววาดจนค่าเดิมให้ผลต่างจากเดิม ให้เพิ่ม `export_policy.RENDERER_VERSION` ไม่อย่างนั้น resume จะข้ามไฟล์ที่วาดด้วยโค้ดเก่า และการวางรูปลง PDF ต้องผ่าน `_insert_upright` เพื่อให้ถูกต้องบนหน้าที่ถูกหมุนหรือครอบ (crop)

## ไฟล์ทั้งหมด

### `domain/` — โครงสร้างข้อมูล
- `models.py` — ชนิด Overlay, โหมดตำแหน่ง, 9 ตำแหน่งมาตรฐาน
- `rules.py` — `RuleGroup` > `RuleBranch` > `RuleCondition`

### `application/` — ตรรกะที่ไม่ใช้ Qt
- `batch.py` — หาไฟล์, จับคู่ต้นทาง-ปลายทาง, manifest
- `export_policy.py` — ความพร้อมของปุ่ม, ตรวจก่อนเริ่ม, fingerprint, ไฟล์ปลายทางซ้ำ
- `export_engine.py` — process pool, ความคืบหน้า, ยกเลิก, resume
- `rule_pipeline.py` — ประเมินและตรวจสอบกฎ
- `rule_mapper.py` — แปลงกฎจาก dict ในหน้าจอเป็น model
- `overlay_mapper.py` — แปลง Overlay จาก dict เป็น spec, ตรวจตัวกรองหน้า, Regex เสี่ยงค้าง
- `overlay_identity.py` — ID ของ Overlay ไม่ให้ซ้ำ
- `positioning.py` — คำนวณตำแหน่ง
- `physical_preflight.py` — ตรวจว่า Overlay แบบมิลลิเมตรไม่ล้นหน้า
- `page_ranges.py` — อ่านช่วงหน้า เช่น `1-3,5,10-`, `last`, `!1` ผู้เรียกต้องส่งจำนวนหน้าของไฟล์มาด้วย
- `text_matching.py` — แปลงข้อความจาก PDF ให้เทียบกันได้และนับคำ ใช้ร่วมกันทุกตัวกรอง ถ้าแก้แล้วผลนับเปลี่ยน ให้เพิ่ม `RENDERER_VERSION`
- `near_matches.py` — หาคำที่สะกดเกือบตรง และคำนวณว่าถ้านับรวมแล้วหน้าที่ตรงเปลี่ยนไปเท่าไร
- `word_judge.py` — คำถามและตัวตรวจคำตอบเมื่อให้ AI ดูว่าคำใกล้เคียงคือคำเดียวกันหรือไม่
- `rule_assistant.py` — `understand_locally` อ่านประโยคง่ายโดยไม่ใช้ AI (โหมด Auto), คำสั่งและรูปแบบคำตอบของ AI, ตรวจคำตอบ, อธิบายเป็นภาษาไทย ไม่ต่ออินเทอร์เน็ตเอง
- `page_search.py` — ทดสอบค้นหาในไฟล์หรือทั้งคิว
- `queue_state.py` — ข้อความสถานะคิว

### `infrastructure/` — อ่านเขียนไฟล์เอกสาร
- `pdf/overlay_service.py` — วาดลง PDF ด้วย PyMuPDF ข้อความถูกแปลงเป็นภาพก่อนเพื่อให้ภาษาไทยถูกต้อง
- `image_overlay_service.py` — วาดลง PNG/JPG ด้วย Pillow
- `openrouter_client.py` — จุดเดียวในโปรแกรมที่ต่ออินเทอร์เน็ต ใช้ `urllib` ไม่มี dependency เพิ่ม
- `secret_store.py` — อ่านและเขียน API key ใน `.env` ที่เดียว ไม่อ่านตัวแปรของ Windows

### `config/` — ไฟล์ตั้งค่า
- `loader.py`, `resources.py` — ค่าของโปรแกรม, ที่อยู่ฟอนต์และ config ทั้งแบบ source และ PyInstaller
- `preferences.py` — ค่าของผู้ใช้ที่ `settings/preferences.toml` ในโฟลเดอร์โปรแกรม
- `portable_paths.py` — เก็บที่อยู่ในโฟลเดอร์โปรแกรมหรือข้างไฟล์ Settings แบบสัมพัทธ์ เพื่อให้ย้ายโฟลเดอร์ได้
- `overlay_preset.py`, `rule_preset.py` — ไฟล์ Settings สองรูปแบบ แยกด้วย `is_rule_preset`

### `presentation/` — หน้าจอ
- `main_window.py` — หน้าจอเกือบทั้งหมด (ดูหัวข้อถัดไป)
- `qt_export_worker.py` — ตัวเชื่อม `ExportEngine` กับ Qt signal
- `ai_dialogs.py` — หน้าตั้งค่า OpenRouter และผู้ช่วยตั้งเงื่อนไข เรียกเน็ตใน thread แยก และทิ้งคำตอบเมื่อปิดหน้าต่าง
- `background_task.py` — รันงานที่รอนานใน thread แยก และพัก garbage collector ระหว่างนั้น เพราะการลบ widget นอก UI thread ทำให้โปรแกรม crash
- `near_words_dialog.py` — ตารางให้ผู้ใช้ติ๊กคำใกล้เคียงที่จะนับรวม และปุ่มให้ AI ช่วยดู
- `page_range_combo.py` — dropdown เลือกหน้าแบบง่าย
- `preview_cache.py` — จำหน้าและ Logo ที่ถอดรหัสแล้ว เพื่อไม่ต้องทำซ้ำทุกครั้งที่แก้ค่า
- `progress_delegate.py` — แถบความคืบหน้าในตาราง
- `resize_handle.py` — จุดลากปรับขนาดบน Preview

## ภายใน `main_window.py`

เลขบรรทัดเป็นค่าประมาณ ให้ค้นจากชื่อเมธอดเป็นหลัก

| บรรทัด | ส่วน | เมธอดหลัก |
|---|---|---|
| 119–305 | widget ย่อย | `RangeSlider`, `Draggable*Item`, `PreviewGraphicsView` |
| 346–735 | โครงหน้าจอ, คิว | `_build_ui`, `_update_pipeline`, `_build_queue_panel` |
| 735–1075 | ผลลัพธ์, แท็บไฟล์/ค้นหา/ประมวลผล | `_capture_results`, `_retry_failed_results`, `_build_*_tab` |
| 1078–1780 | ตัวแก้ Rule Group | `_add_rule_group`, `_rule_controls_changed`, `_activate_rule_branch` |
| 1783–2070 | Layer, แผง Preview และคุณสมบัติ | `_duplicate_overlay`, `_move_layer`, `_build_properties_panel` |
| 2073–2350 | ปลายทาง, ตัวกรองหน้า | `_populate_queue`, `_apply_output_folder`, `_page_filter_changed` |
| 2351–2745 | โหลดไฟล์, ความพร้อม, อัปเดตคิว | `_load_input_folder_files`, `_refresh_batch_readiness`, `_load_source` |
| 2749–3105 | เพิ่ม Overlay, บันทึก/โหลด Settings | `_append_overlay`, `_load_overlay_settings_file`, `_rule_models` |
| 3108–3505 | เลือกและแก้คุณสมบัติ | `_select_overlay`, `_property_changed`, `_position_mode_changed` |
| 3509–3715 | Export | `_start_export`, `_export_finished`, `_cancel_export` |
| 3719–4039 | ซูม, วาด Preview, ลากวาง, ปิดโปรแกรม | `_draw_preview_overlays`, `_preview_item_dropped`, `closeEvent` |

ธง `_updating_properties` และ `_updating_rules` กัน signal วนกลับตอนโค้ดเป็นคนตั้งค่าช่องกรอกเอง

## เทสต์และการสร้างตัวติดตั้ง

- `tests/unit/` — ตรรกะรายโมดูล ชื่อไฟล์ส่วนใหญ่ตรงกับโมดูล
- `tests/integration/test_main_window_ui.py` — พฤติกรรมหน้าจอ
- `tests/integration/test_overlay_service.py`, `test_image_overlay_service.py` — ผลการวาดจริง
- `tests/smoke/` — ติดตั้งจาก zip ต้องใส่ `--run-installer-smoke`
- `pytest` ต้องมี coverage รวมอย่างน้อย 75% ถ้ารันเฉพาะบางไฟล์ให้ใส่ `--no-cov`
- `build.bat` รัน lint และเทสต์ แล้วสร้าง `dist/MTPDFLogo-installer.zip`

## จุดที่ควรระวังหรือปรับปรุง

1. **อย่าเปิดหรือย่อ Logo ซ้ำทุกหน้า** — `_apply_image`, `text_cache` และ `physical_cache` (รวมถึง `PreviewCache` ในหน้าจอ) ต้องเช็ก cache ก่อนเปิดไฟล์รูป Logo 3840×2160 ใช้เวลาประมาณ 0.3–0.6 วินาทีต่อครั้ง คุณสมบัติใหม่ที่เปลี่ยนหน้าตา Logo ต้องอยู่ใน `cache_key` ด้วย
2. **`main_window.py` ใหญ่เกินไป** — ถือทั้งสถานะ กฎ คิว Preview และ Export ส่วนที่น่าแยกก่อนคือตัวแก้ Rule Group และตัววาด Preview
3. **เงื่อนไข resume เขียนซ้ำสองที่** — `is_resume_match` และใน `ExportEngine.run` ต้องแก้พร้อมกัน
4. **เขียน/อ่าน Overlay ลง TOML ซ้ำสองที่** — `overlay_preset.py` และ `rule_preset.py`
5. **Preview ใช้ตัววาดข้อความเดียวกับ Export** — `render_text_layer` (PDF) และ `render_image_text` (รูปภาพ) ถ้าแก้การวาดข้อความ ให้แก้ที่สองฟังก์ชันนี้ อย่าวาดด้วยฟอนต์ของ Qt แยกต่างหาก
6. **โค้ดที่มีแต่เทสต์เรียกใช้** — `batch.BatchRunner`, `batch.discover_pdf_files`, `models.OverlayItem`
