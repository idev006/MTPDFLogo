# MTPDFLogo — Single Source of Truth

สถานะ: v0.4.0 — งานที่ค้างและผลตรวจล่าสุดอยู่ใน [HANDOFF_TH.md](HANDOFF_TH.md)

## ขอบเขตที่ยืนยันแล้ว

- Desktop application สำหรับ Windows และ Linux
- Python 3.12 จาก `.venv`
- Source code อยู่ใต้ `app/`
- GUI ใช้ PySide6
- ไม่มี database, SQLAlchemy หรือ Alembic
- ใช้ TOML สำหรับ runtime configuration
- Font bundle อยู่ที่ `app/mtpdflogo/resources/assets/fonts/`
- ผู้ใช้เพิ่ม Text, Logo หรือทั้งสองชนิดได้หลายรายการ
- แต่ละรายการตั้งค่าแยกกันได้อย่างอิสระ
- ผู้ใช้สร้าง Rule Group ได้หลายกลุ่ม; แต่ละกลุ่มเป็น ordered `if/elif/else` chain และแต่ละ Branch มี Text/Logo Layers ของตนเองจำนวน 0..N รายการ
- ช่วงจำนวนครั้งเขียนเป็น `[min,max]` และเป็น inclusive เสมอ: `min <= n <= max`; `[3,3]` เท่ากับ `n = 3`
- Rule Group หนึ่งกลุ่มเลือก Branch แรกที่เปิดใช้งานและตรงเงื่อนไขเท่านั้น; ถ้าไม่ตรงจึงเลือก Else ที่เปิดใช้งาน
- Branch ปกติมี Conditions ได้ 1..N ข้อ และกำหนดตัวเชื่อมได้ว่า `all` (AND) หรือ `any` (OR); Condition แต่ละข้อเปิด `negate` (NOT) ได้
- Condition แต่ละข้อกำหนด keyword/regex, inclusive occurrence range, case sensitivity และ scope (`page`/`document`) ของตนเอง
- Condition ที่ disabled ถูกตัดออกจากการคำนวณโดยไม่ลบค่า; Branch ปกติที่ไม่มี Condition เปิดใช้งานต้องไม่ match และต้องถูก preflight block
- Rule Group หลายกลุ่มประเมินแยกกันและรวม Layers จาก Branch ที่ตรงของแต่ละกลุ่มตามลำดับ Group
- การนับเลือกได้ทั้งต่อหน้า (`page`) และรวมทั้งเอกสาร (`document`) แต่การวางผลลัพธ์ยังเกิดบนแต่ละหน้าที่ผ่าน page range
- ผู้ใช้ต้องวาง Text/Logo ได้ 2 วิธี: เลือกตำแหน่งมาตรฐานจาก dropdown 9 จุด หรือ drag-and-drop วางอิสระบน preview
- ตำแหน่งแบบ drag-and-drop เก็บเป็น percent (`absolute`) หรือมิลลิเมตร (`fixed_mm`) ตามโหมดที่เลือก ไม่ใช่ screen pixel
- ผู้ใช้ต้องเลือกหน้า preview ของ PDF ได้ก่อนวาง Text/Logo เพื่อให้การวางตำแหน่งอ้างอิงหน้าที่ต้องการ ไม่จำกัดหน้าแรก
- Preview ต้องซูมเข้า/ออกและ Fit ได้ โดยการ redraw จากการแก้ Text/Logo ต้องไม่รีเซ็ต zoom
- UI ต้องมีทางเลือกที่ชัดเจนสำหรับเพิ่ม Text+Logo พร้อมกันใน workflow เดียว
- ประมวลผลหลาย PDF/รูปภาพแบบแยกไฟล์ ไม่รวม PDF
- รองรับ PDF แนวตั้ง แนวนอน และเอกสารที่มี orientation ผสมกันภายในไฟล์เดียว
- รองรับรูปภาพ `png`, `jpg`, `jpeg` โดยใช้ Text/Logo settings ชุดเดียวกับ PDF
- ผู้ใช้ต้องเลือกไฟล์ได้ทั้งไฟล์เดียวและหลายไฟล์ผ่านปุ่ม `เลือกไฟล์` เพียงปุ่มเดียว
- ผู้ใช้ต้องเลือก Input Folder สำหรับ batch ได้จาก toolbar หรือ Batch Queue panel โดยกำหนดได้ว่าจะ recursive หรือไม่ และจำกัดความลึกกี่ชั้น
- การเลือกไฟล์ต้องไม่บังคับเลือก destination folder ในจังหวะเดียวกัน
- ผู้ใช้ตั้งค่า output folder แยกต่างหาก และระบบต้องจำ path ล่าสุดไว้เพื่อความสะดวก
- ผู้ใช้ตั้งค่า output folder ได้ 2 วิธี: กด `เลือก Folder...` หรือวาง path ลง textbox
- Textbox สำหรับ input/output folder ต้องยาวพอให้อ่าน path ได้ใน panel ซ้าย โดยไม่บีบเป็นช่องสั้น
- ผู้ใช้ต้องเลือกได้ว่าจะเปิด output folder อัตโนมัติเมื่อ Batch สำเร็จครบทุกไฟล์หรือไม่ โดย default ต้องปิดไว้และจำค่าเป็น preference
- ผู้ใช้ต้องบันทึก/โหลดชุด Overlay Settings เป็นไฟล์ TOML ได้
- ไฟล์ Settings ต้องเป็น "งาน" ที่ครบในตัว: ตาราง `[job]` เก็บโฟลเดอร์ต้นทาง ปลายทาง และตัวเลือกโฟลเดอร์ ไฟล์เก่าที่ไม่มี `[job]` ต้องเปิดได้และไม่เปลี่ยนโฟลเดอร์บนหน้าจอ
- เปิดงานที่มีโฟลเดอร์ต้นทางต้องโหลดไฟล์เข้า Queue แต่ห้ามเริ่ม Batch เอง; ไฟล์จากโฟลเดอร์ของงานก่อนหน้าต้องไม่ค้างใน Queue ส่วนไฟล์ที่ผู้ใช้เลือกหรือลากมาเองต้องคงไว้
- ตอนเปิดโปรแกรมผู้ใช้เลือกได้ว่าจะเปิด Settings ล่าสุด (ค่าเริ่มต้น), Default หรือเริ่มจากหน้าว่าง เก็บใน `behavior.startup_settings` ของ preferences.toml
- หัวหน้าต่างต้องแสดงชื่อชุดที่เปิดอยู่และเครื่องหมาย `*` เมื่อมีการแก้ที่ยังไม่บันทึก; Ctrl+S บันทึกทับชุดนั้น, Ctrl+Shift+S บันทึกเป็นชื่อใหม่, บันทึก Default เป็นสำเนาและไม่เปลี่ยนชุดที่เปิดอยู่
- ผู้ใช้เลือกรูป Logo จากที่ใดก็ได้ ตอนบันทึกต้องคัดลอกรูปเข้า `<ชื่อไฟล์ Settings>_files` ข้างไฟล์ Settings และเก็บเป็น relative path โดยไม่แก้ไฟล์ต้นฉบับและไม่เขียนทับรูปอื่นที่ชื่อซ้ำ
- ตอนเปิด Settings ให้ใช้รูปที่เก็บไว้ก่อน ถ้าไม่พบให้ใช้ที่อยู่เดิม (`asset_source`); ไฟล์เก่าที่เก็บ absolute path ต้องเปิดได้
- ข้อความใน Layer ใส่ค่าอัตโนมัติได้: `{วันที่}`, `{วันที่สั้น}`, `{เวลา}`, `{ชื่อไฟล์}`, `{หน้า}`, `{จำนวนหน้า}`, `{เลขรัน}`; Preview, การตรวจขอบ และ Export ต้องใช้ตัวเติมเดียวกัน (`application/text_tokens.py`) ข้อความในปีกกาที่ไม่รู้จักให้คงตามที่พิมพ์
- `{เลขรัน}` ตรงกับคอลัมน์ # ของ Queue; `{เลขรัน:0051}` เริ่มที่ 51 และเติมศูนย์ให้ครบ 4 หลัก; การลองใหม่ต้องใช้เลขเดิม
- ไฟล์ที่เสร็จแล้วจะไม่ถูกทำซ้ำเพียงเพราะวันที่เปลี่ยน แต่ถ้าเลขรันของไฟล์เปลี่ยนต้องไม่ถือว่าเสร็จแล้ว
- ก่อนปิดโปรแกรมหรือเปิดชุดอื่นทับงานที่ยังไม่บันทึก ต้องถามบันทึก/ไม่บันทึก/ยกเลิก; การเปลี่ยนโฟลเดอร์ต้นทางอย่างเดียวไม่นับเป็นการแก้
- ผู้ใช้ลาก PDF/รูปภาพ โฟลเดอร์ หรือไฟล์ Settings มาวางในหน้าต่างได้ โดยแทนที่ Queue เดิมเหมือนปุ่มเลือกไฟล์
- โปรแกรมต้องจำ folder ล่าสุดที่ผู้ใช้ใช้ Save/Load Overlay Settings โดยแยกจาก PDF folder และ output folder
- โปรแกรมต้องมี Settings ล่าสุดสูงสุด 10 รายการ (ชื่อซ้ำต้องแสดงโฟลเดอร์กำกับ), รองรับการบันทึก/โหลด Default Settings, และเตือนแบบไม่ block หาก preset อ้างถึง logo file ที่ไม่มีอยู่
- ผู้ใช้ต้องเปิด output folder ปลายทางเองได้จากปุ่มข้าง output textbox โดยไม่ต้องรอ Batch สำเร็จ
- Batch output ต้องเป็นหนึ่ง output ต่อหนึ่ง input และรักษาโครงสร้าง subfolder ได้เมื่อเลือกใช้
- ในแต่ละไฟล์ประมวลผลทีละหน้าและใช้ parallel ระดับไฟล์
- ผู้ใช้ต้องกำหนดจำนวน workers สำหรับ parallel processing ได้จาก UI
- ผู้ใช้ต้องกรองหน้า PDF ตามจำนวนคำหรือ regex ที่พบในหน้านั้นได้ โดยนับจาก text layer ของ PDF และ normalize ภาษาไทยก่อนเทียบ
- ผู้ใช้ต้องกรองหน้า PDF ด้วยช่วงหน้าได้ เช่น `1-3,5,10-` โดยใช้ร่วมกับ keyword/regex หรือใช้เฉพาะช่วงหน้าอย่างเดียวได้
- ช่วงหน้านับจากท้ายและยกเว้นได้: `last`, `last-1`, `last-2-last`, `!1`, `!last`; ถ้ามีแต่ส่วนยกเว้นหมายถึงทุกหน้าที่เหลือ และคำนวณจากจำนวนหน้าจริงของแต่ละไฟล์
- ผู้ใช้เลือกหน้าแบบง่ายได้จาก dropdown (ทุกหน้า, หน้าแรก, หน้าสุดท้าย, ยกเว้นหน้าแรก/สุดท้าย, กำหนดเอง) โดยไม่ต้องใส่คำค้น; ค่าเริ่มต้นคือทุกหน้า
- ผู้ใช้หาคำใกล้เคียงกับคำค้นได้ทั้งใน Page Filter และ Condition แล้วเลือกเองว่าคำใดนับรวม ห้ามเลือกให้ล่วงหน้า; ทำในเครื่องทั้งหมด ไม่ส่งข้อมูลออก
- AI เป็นทางเลือกผ่าน OpenRouter ผู้ใช้เลือกโมเดลเองและเลือกโหมดได้ 3 แบบ: `Auto` โปรแกรมอ่านประโยคง่ายเองก่อนและถาม AI เฉพาะที่ไม่เข้าใจ, `Use AI` ถาม AI ทุกครั้ง, `Not use AI` (ค่าเริ่มต้น) ไม่เชื่อมต่อ AI และโปรแกรมต้องใช้งานได้ครบ
- ผู้ใช้ต้องทดสอบ Search/Regex ได้ 2 ระดับ: ไฟล์ preview ปัจจุบัน และ PDF ทั้งหมดใน Queue โดยรูปภาพถูกข้ามเพราะไม่มี text layer
- Regex จากผู้ใช้ต้องมี safe-regex guard เบื้องต้น เช่น จำกัดความยาว pattern และ block nested quantifier ที่เสี่ยงค้าง
- ต้องรองรับ pytest และ zip installer สำหรับ Windows ที่สร้าง `.venv` ด้วย Python 3.12 ของเครื่อง; ถ้าไม่มี `install.ps1` ต้องดาวน์โหลด Python มาไว้ใน `.python` ของโฟลเดอร์โปรแกรมและตรวจ SHA-256 ก่อนใช้ โดยไม่ต้องใช้สิทธิ์ผู้ดูแล; ไม่ส่ง `.venv` ไปเครื่องอื่น
- Linux ต้องมี `install.sh` และ `start.sh` สำหรับ source zip โดยใช้ Python 3.12 และ `.venv/bin/python`
- ต้องมี Windows CI บน GitHub Actions สำหรับ lint, pytest coverage gate, runtime import smoke, build zip และ installer smoke
- ต้องมี Linux CI สำหรับ headless lint/test/import smoke และ launcher contract อย่างน้อยก่อน claim cross-OS regression safety

## Performance baseline

- ไม่ render ทุกหน้าเป็นภาพระหว่าง export
- ใช้ bounded process pool สำหรับ batch
- cache asset ที่ใช้ซ้ำภายในงาน
- ใช้ temporary output และ atomic replace
- มี progress, cancel, resume และ error isolation
- Release pipeline ต้องพิสูจน์ clean source zip ว่าไม่มี `.venv`, cache, `.pyc`, `.egg-info`, `build/` หรือ `dist/` ติดไป

## UI/UX and process pipeline

- หน้าจอหลักต้องเป็น workflow เดียวที่อ่านง่าย: เลือกไฟล์/โฟลเดอร์ -> ตั้ง Text/Logo -> ตั้ง Output -> เริ่ม Batch -> ตรวจ Output
- ต้องมี pipeline status ที่สะท้อนสถานะจริงของงาน ไม่ใช่ข้อความตกแต่ง
- ปุ่ม `เริ่ม Batch` ต้องเริ่มงานเท่านั้น ห้ามประมวลผลอัตโนมัติหลังเลือกไฟล์
- การเลือกไฟล์และการเลือก Output Folder ต้องเป็นคนละ control ชัดเจน
- ปุ่มเลือกไฟล์ต้องมีปุ่มเดียว: `เลือกไฟล์`
- Queue table เป็น control หลักของ batch และต้องแสดง input, page count, output, progress, status, error ต่อไฟล์
- Preview และ Queue อยู่คนละแท็บหลักและใช้พื้นที่แนวตั้งเต็มแท็บ ผู้ใช้ลาก splitter ปรับสัดส่วน panel ภายในแต่ละแท็บได้
- Queue table ต้องแสดง error ต่อรายการและมีทางให้ผู้ใช้เปิดรายละเอียด error แบบคัดลอกไปส่งต่อ/ตรวจสอบได้
- Batch Queue ต้องมี controls สำหรับ Input Folder, recursive, depth limit, และ preserve folder structure
- Batch Queue ต้องมี control `Workers` สำหรับจำนวนไฟล์ที่จะประมวลผลพร้อมกัน
- Numeric controls ใน Batch Workspace เช่น depth และ workers ต้องมี slider สำหรับปรับเร็ว และยังคง spinbox สำหรับค่าที่ต้องการความแม่นยำ
- Search occurrence thresholds ต้องใช้ range slider เดียวสำหรับกำหนดช่วงอย่างน้อย/ไม่เกินในช่วง 0-100 เพื่อป้องกัน min มากกว่า max และยังคง spinbox คู่ไว้สำหรับกรอกเลขตรง ๆ
- หน้าหลักแบ่ง 3 แท็บ: `ออกแบบลายน้ำ`, `ไฟล์และการประมวลผล`, `ผลลัพธ์`
- แท็บไฟล์และการประมวลผลมี horizontal splitter: settings ด้านซ้ายและ queue ด้านขวา เริ่มต้นให้คิวได้พื้นที่มากกว่า
- Settings Tabs แบ่งตามงานผู้ใช้: ไฟล์และปลายทาง, Search/ช่วงหน้า, Processing
- Queue แสดง actions, summary, overall progress และตารางที่เลื่อนเอง โดยมีปุ่มเริ่ม/หยุดกับเหตุผล readiness อยู่ใต้ splitter ตลอด
- Batch Workspace tabs หรือ panels ที่มี controls จำนวนมากต้อง scroll ได้เฉพาะภายในพื้นที่นั้น ห้ามทำให้ทั้งหน้าจอ desktop scroll แบบ browser
- Settings ต้องมี vertical scroll เฉพาะเนื้อหาเมื่อพื้นที่ไม่พอ เพื่อรองรับจอเตี้ยและ Windows display scaling โดยไม่ดัน Preview/Queue ออกจากหน้าจอ และไม่แสดง scrollbar ถ้าเนื้อหาไม่ล้น
- Settings content ใน scroll area ต้องไม่ถูก squeeze ต่ำกว่า layout `sizeHint`; ถ้าพื้นที่ไม่พอต้อง scroll ไม่ใช่ clip ด้านล่างของ controls
- Queue ต้องให้ QTableWidget เป็นเจ้าของ vertical/horizontal scrolling เอง โดย header/actions/summary/progress ยังอยู่ด้านบน ไม่ใส่ scroll ซ้อนทั้ง panel และไม่บีบคอลัมน์ชื่อไฟล์จนอ่านไม่ได้
- Batch Workspace ต้องมี summary จำนวนไฟล์และ readiness เพื่อให้ผู้ใช้ไม่ต้องอ่านสถานะจากตารางอย่างเดียว
- Batch Workspace ต้องมี overall progress bar เพื่อให้ผู้ใช้เห็น progress รวมของ queue โดยไม่ต้องอ่านทีละ row
- ข้อความใน UI ต้องเป็น action-oriented: ชื่อ control ต้องบอกสิ่งที่จะเกิดขึ้นเมื่อผู้ใช้กด
- Empty state ของ Preview/Properties ต้องนำทางผู้ใช้ว่าขั้นตอนแรกควรทำอะไร
- UI ต้องใช้ OS-native theme เป็นหลัก เพื่อให้หน้าตาเข้ากับ Windows/Linux และลดภาระดูแล custom style
- แถบล่างของหน้าต่างและ `About Dev` ต้องแสดงเวอร์ชันและวันที่อัปเดตล่าสุด จาก `__version__` และ `__updated__` ใน `app/mtpdflogo/__init__.py` (แก้ทุกครั้งที่ออกเวอร์ชันใหม่)
- UI ต้องมี `About Dev` เพื่อให้เครดิต `Developer: Masteriii (MT)` โดยไม่ใส่ข้อมูลส่วนตัว/ข้อมูลระบุตัวตนเกินจำเป็น
- UI สำหรับงานจำนวนมากต้องเน้น scan ได้เร็ว, spacing สม่ำเสมอ, และสถานะสำคัญต้องมองเห็นทันที
- Layout หลักต้องให้ Preview เป็นพื้นที่ทำงานหลักโดย default เพราะผู้ใช้ต้องตรวจตำแหน่ง/ขนาด/หมุน/opacity จากภาพเอกสารจริง
- Preview อยู่ใน horizontal splitter ระหว่าง Overlay Items และ Properties ให้ Preview ได้สัดส่วนเริ่มต้นใหญ่ที่สุด มีคำสั่งซ่อน/แสดง panel ข้างและคืนค่าเค้าโครง
- สัดส่วน splitter และ geometry บันทึกใน `[layout]` ของ preferences.toml; restore ต้องปรับหน้าต่างให้อยู่ในพื้นที่จอ
- แท็บผลลัพธ์เก็บ snapshot รอบล่าสุดแยกจากคิว จึงยังตรวจผลได้หลังล้างคิว มีคำสั่งเปิดไฟล์/โฟลเดอร์ ดู error และลองใหม่เฉพาะ Failed ผ่าน preflight เดิม
- Splitter handles ต้องมองเห็น/จับลากง่าย มี cursor และ tooltip ที่สื่อว่า resize panel ได้ แต่ visual ต้องบางและไม่เด่นจนแย่งความสนใจจาก preview
- Settings ของ Text/Logo ต้องบันทึก/โหลดเป็น preset ได้ เพื่อรองรับ process ซ้ำและลด human error
- Rule Editor ใช้ Decision Ladder แสดง `If / Elif / Else`; ผู้ใช้ไม่ต้องเขียนโค้ดหรือ syntax `[min,max]` เอง
- หน้าจอออกแบบต้องมี tabs `เงื่อนไข` และ `Layers`; การเลือก Branch เปลี่ยน Layer collection ที่แก้ไขและ Preview ต้องบอก Branch ที่ตรงจริงบนหน้าปัจจุบัน
- Layer panel ใช้แนวคิด Photoshop: เปิด/ปิดด้วย checkbox/eye, ล็อกการลาก/resize, duplicate, ลบ และจัดลำดับหน้า-หลัง
- สถานะเปิด/ปิดมี 3 ระดับและต้องบันทึกใน Settings: Rule Group, Branch และ Layer
- Compound mode มีสถานะเปิด/ปิดระดับ Condition เพิ่มอีกหนึ่งระดับและต้องบันทึกใน Settings
- Rule Editor ต้องมี vertical scroll ของตนเอง; Condition Stack และ form ห้ามถูกบีบต่ำกว่า
  ความสูงที่อ่าน/ใช้งานได้เมื่อหน้าต่างเตี้ยหรือ panel แคบ และห้ามใช้ horizontal scroll
  ครอบทั้ง Rule Editor
- Layer ใหม่และสำเนาอยู่ด้านหน้าสุด (แถวบนสุด); Layer ที่ล็อกลบไม่ได้; ปุ่ม Delete มีผลเฉพาะรายการที่มีโฟกัส (Layer, Preview หรือ Queue)
- ล้อเมาส์บน ComboBox/Slider และช่องตัวเลขที่ไม่ได้โฟกัสต้องเลื่อน panel ไม่ใช่เปลี่ยนค่า
- Layer ปิดใช้งานต้องไม่แสดงใน Preview และไม่ถูก Export; การปิดไม่ลบค่าของ Layer

## Batch contract

- Input: รายการ PDF/รูปภาพหนึ่งไฟล์หรือหลายไฟล์จาก file picker เดียว
- Input Folder: โหลดรายการ PDF/รูปภาพจาก folder ตามค่า recursive/depth ที่ผู้ใช้กำหนด
- Output: `input_name-watermask.ext` ใน output folder ที่เลือก
- เมื่อเปิด `รักษาโครงสร้างโฟลเดอร์ต้นฉบับ` output ต้องคง relative path จาก Input Folder
- ผู้ใช้ต้องสามารถเลือก output folder ปลายทางได้ก่อนเริ่ม Batch
- Output folder จาก textbox ต้องถูก validate ว่ามีอยู่จริงและเป็น folder ก่อน enable `เริ่ม Batch`
- การเลือกไฟล์ครั้งใหม่ให้แทนที่ queue เดิม เพื่อให้รายการที่เห็นในตารางคือรายการที่จะประมวลผลจริง
- หลัง export เสร็จ ผู้ใช้ต้องสามารถล้าง queue เดิมและเลือกไฟล์ชุดใหม่เพื่อเริ่มรอบใหม่ได้โดยไม่ต้องปิดโปรแกรม
- หลัง export เสร็จ controls ต้องกลับสู่สถานะพร้อมใช้งานโดยไม่บังคับให้ผู้ใช้เคลียร์ค่าเดิม: ปุ่ม Start ต้องกลับมา enabled เมื่อ queue/output ยัง valid และปุ่ม Cancel ต้อง disabled
- ระบบต้องแสดง output folder ปัจจุบันอย่างชัดเจน และตรวจสอบสิทธิ์เขียน/พื้นที่ว่างก่อนเริ่ม
- Output Folder ต้องไม่อยู่ภายใน Input Folder เพื่อป้องกันการประมวลผลไฟล์ output ซ้ำในรอบถัดไป
- ถ้า `overwrite = false` ผู้ใช้ต้องเลือกเขียนทับอย่างชัดเจนก่อนแทนที่ output เดิม (ตัวเลือกบนหน้าจอ หรือปุ่มในกล่องถาม ซึ่งมีผลเฉพาะรอบนั้น) ยกเว้นกรณี resume ที่ manifest ยืนยันว่า output นั้นเสร็จแล้วด้วย settings เดิม
- Batch ต้องมี overlay ที่ทำงานจริงอย่างน้อยหนึ่งรายการก่อนเริ่ม: text ต้องไม่ว่าง และ logo ต้องมีไฟล์ที่มีอยู่จริง
- output ต้องไม่ทับไฟล์ต้นฉบับใด ๆ ใน queue เดียวกัน แม้เปิดเขียนทับ
- ถ้า process ลูกปิดตัวเอง ต้องลองไฟล์ที่ค้างอยู่ใหม่ทีละไฟล์ เพื่อให้ล้มเหลวเฉพาะไฟล์ที่เป็นสาเหตุ; ถ้าเขียนไฟล์สถานะไม่ได้ ต้องทำงานต่อแล้วแจ้งในผลลัพธ์
- ผลลัพธ์ต้องเตือนเมื่อไฟล์ต้นฉบับเสียหาย และเมื่อเงื่อนไขข้อความเจอหน้าสแกนที่อ่านข้อความไม่ได้
- การเพิ่ม Rule Group แรกต้องย้าย Text/Logo เดิมเข้า Branch แรก ห้ามทำให้หายจากงาน
- ห้าม merge หรือ combine PDF หลายไฟล์
- ไฟล์หนึ่งล้มเหลวต้องไม่หยุดไฟล์อื่นเมื่อ `continue_on_error = true`
- สถานะต้องแยกต่อไฟล์: `pending`, `processing`, `completed`, `failed`, `cancelled`
- ปุ่มหยุด Batch ต้องเป็น safe cancel: หยุดรับงานใหม่/ยกเลิกงานที่ยังไม่เริ่ม, แสดง `Stopping` ระหว่างหยุด, แล้ว mark งานที่ไม่เสร็จเป็น `Cancelled` โดยไม่ทำลาย output ที่เขียนเสร็จแล้ว
- การปิดโปรแกรมระหว่าง Batch ต้องไม่ปิดทันทีโดยปล่อย worker เขียนไฟล์ต่อแบบเงียบ ๆ ต้องถามผู้ใช้และสั่ง cancel ก่อน
- Worker หนึ่งตัวรับผิดชอบ PDF หนึ่งไฟล์ในช่วงเวลาหนึ่ง
- ภายในไฟล์ประมวลผลทีละหน้าแบบ streaming
- Worker หนึ่งตัวรับผิดชอบรูปภาพหนึ่งไฟล์ในช่วงเวลาหนึ่ง และรายงาน progress เป็น 1/1
- จำนวน workers ต้องมาจากค่าที่ผู้ใช้ตั้งใน UI โดยมี default จาก `config/app.toml`

## SSOT rules

1. Requirement และ architectural decisions ที่ขัดแย้งกันให้ยึดไฟล์นี้เป็นหลักจนกว่าจะมีการแก้ไข
2. Runtime defaults อยู่ใน `config/app.toml`
3. Domain rules อยู่ใน `app/mtpdflogo/domain/`
4. UI ห้ามเป็นเจ้าของ business logic; export policy/resume/output conflict ต้องอยู่ใน `app/mtpdflogo/application/`
5. ทุก feature ใหม่ต้องมี test ที่เหมาะสม

## Current decisions

- การอ่านและนับคำต้องผ่าน `application/text_matching.py` ที่เดียวทั้ง Page Filter และ Rule Group; แก้อัตโนมัติเฉพาะอักษรที่รู้แน่ว่าเป็นข้อความเดียวกัน ส่วนที่ไม่แน่ใจต้องให้ผู้ใช้ยืนยันผ่านคำใกล้เคียง
- อักษรละตินที่ PDF ใช้แทนวรรณยุกต์/ตัวเลข (เช่น `É`, `Ś`) แปลงเป็นไทยเฉพาะเมื่ออยู่ติดข้อความไทย เพื่อไม่กระทบภาษาอื่น
- คำที่ยืนยันเก็บใน `accepted_words` ของ Settings (เขียนเฉพาะเมื่อมี) รวมใน fingerprint และถูกล้างเมื่อเปลี่ยนคำค้น; หนึ่งตำแหน่งในหน้านับได้ครั้งเดียว; ใช้กับ Regex ไม่ได้
- AI แนะนำได้ว่าคำใกล้เคียงเป็นคำเดียวกับคำค้นหรือไม่ แต่ห้ามติ๊กให้ผู้ใช้; คำตอบที่ขาดหรือขัดกันให้ถือเป็นไม่แน่ใจ
- AI มีหน้าที่เสนอค่าตอนตั้งเงื่อนไขเท่านั้น ห้ามเรียก AI ระหว่าง export; ผลที่เสนอต้องผ่านการตรวจเดียวกับกฎปกติ แสดงจากค่าที่จะใช้จริง และใช้เมื่อผู้ใช้กดยืนยันเท่านั้น
- ส่งให้ AI เฉพาะประโยคที่ผู้ใช้พิมพ์ และคำใกล้เคียงเมื่อผู้ใช้เปิด `send_document_words` (ปิดเป็นค่าเริ่มต้น) โดยส่งเฉพาะคำค้นกับคำที่คล้าย ไม่ส่งข้อความรอบข้าง ชื่อไฟล์ หรือเลขหน้า และต้องแสดงคำให้ยืนยันก่อนส่งทุกครั้ง; ข้อมูลจากเอกสารชนิดอื่นต้องมีสวิตช์แยกแบบเดียวกัน; คำขอต้องกำหนด `data_collection=deny` เสมอ
- API key เก็บใน `.env` ข้างโปรแกรมที่เดียว ชื่อ `OPENROUTER_API_KEY`; ห้ามอ่านหรือเขียนตัวแปรชื่อเดียวกันของ Windows แม้เป็นทางสำรอง เพราะโปรแกรมอื่นใช้ชื่อนี้กับ key คนละตัว; `.env` ต้องอยู่ใน `.gitignore` และห้ามใส่ในตัวติดตั้ง; ห้ามเขียน key ลง config, Settings หรือข้อความ error; โหมดและชื่อโมเดลอยู่ใน `[ai]` ของ `preferences.toml`
- ค่าตั้งของผู้ใช้ทั้งหมดอยู่ในโฟลเดอร์โปรแกรม: `settings/preferences.toml` และ `.env`; โฟลเดอร์ `settings` ต้องอยู่ใน `.gitignore` และห้ามใส่ในตัวติดตั้ง เพราะมีชื่อโฟลเดอร์ของผู้ใช้
- โปรแกรมต้อง portable: ห้ามอ่านหรือเขียนค่าตั้งใน AppData, registry หรือที่อื่นนอกโฟลเดอร์โปรแกรม; ที่อยู่ซึ่งอยู่ในโฟลเดอร์โปรแกรมหรือข้างไฟล์ Settings ต้องเก็บแบบสัมพัทธ์ผ่าน `config/portable_paths.py`
- `build-portable.bat` สร้าง `dist\MTPDFLogo-portable.zip` แบบโฟลเดอร์เดียว เปิดได้โดยไม่ต้องมี Python; ห้ามใส่ `.env` และ `settings`
- ปุ่มทดสอบการเชื่อมต่อ OpenRouter ตรวจ key และรายชื่อโมเดลเท่านั้น ห้ามถามโมเดลเพราะมีค่าใช้จ่าย; ห้ามส่งคำขอซ้ำเอง; โมเดลที่หายไปต้องแจ้งให้ผู้ใช้เลือกใหม่ ห้ามเปลี่ยนให้เอง
- Search diagnostics และ PDF export ต้องใช้ `PageTextRule.matches_count` เดียวกัน รวม min/max และ page ranges; totals ของ Search นับเฉพาะหน้าที่ผ่านเงื่อนไข
- ตัวนับอาจหยุดที่ max+1 สำหรับหน้าที่เกินขอบบน ห้ามรายงานค่านั้นเป็นจำนวนจริงของหน้าที่ถูกปฏิเสธ
- UI max=0 ยังคงหมายถึงไม่จำกัด ต้องแสดงให้ชัดและไม่ลดค่า minimum ตามไปด้วย
- รายการ Text/Logo ที่เลือกมีจุดจับมุมล่างขวาเพื่อปรับขนาดด้วยเมาส์ รักษาสัดส่วน และเขียนค่ากลับ `font_size`/`logo_size` เดิม; ไม่เปลี่ยน position mode หรือ rotation
- ห้าม rebuild graphics scene ระหว่าง mouse press ที่กำลังเลือก overlay; commit resize หลัง event dispatch เพื่อไม่ลบ graphics item ที่รับ event อยู่

- Batch busy state อ้างอิง worker/thread ownership จน `QThread.finished` cleanup เสร็จ ห้ามใช้สถานะ enabled ของปุ่ม Stop เป็นหลักฐานว่างานจบ
- คำสั่งเริ่ม/เลือกไฟล์/เปลี่ยนปลายทาง/ล้างคิวต้องตรวจ busy ใน handler และปิด controls ที่เกี่ยวข้องระหว่างรันหรือหยุด; cleanup คืน controls และคำนวณ readiness ใหม่โดยรักษาค่าเดิม
- เริ่มรอบใหม่หลัง preflight ผ่านจึง reset status/progress/error ของ jobs รอบนั้น; กดหยุดซ้ำต้องไม่ส่ง cancel ซ้ำ
- Progress ในคิวใช้ native delegate พร้อมเปอร์เซ็นต์/จำนวนหน้าจาก worker events และค่าตัวเลขใน item model ไม่สร้าง QProgressBar widget ต่อแถว

- Overlay model คือ `OverlayItem` หนึ่งรายการต่อหนึ่ง Text หรือ Logo
- Multi-rule domain contract อยู่ใน `domain/rules.py`; pure evaluator อยู่ใน `application/rule_pipeline.py`; UI dictionary mapping อยู่ใน `application/rule_mapper.py`
- Rule preset ใช้ TOML schema 6 และเก็บ hierarchy `rule_groups -> branches -> conditions/overlays`; schema 5 ต้อง migrate ในหน่วยความจำเป็นหนึ่ง Condition ต่อ Branch และ preset schema 1-4 ยังโหลดใน legacy mode ได้
- โหมด legacy และ multi-rule ต้องอยู่ร่วมกันได้: ถ้าไม่มี Rule Group ให้ใช้ flat overlays + Page Filter เดิม; ถ้ามี Rule Group ให้ Rule Pipeline เป็นเจ้าของการเลือก Layers และไม่ใช้ Page Filter เดิมซ้ำ
- Batch readiness ต้องแยก `invalid_page_filter` ของโหมด legacy ออกจาก `invalid_rules`
  ของ multi-rule; เมื่อมี Rule Group ค่า Search/Page Filter เดิมห้าม block การเริ่มงาน และ tooltip
  ของปุ่ม Start ต้องแสดง validation issue ของ Rule/Condition ที่เป็นสาเหตุจริง
- Rule evaluation อ่าน text layer ของแต่ละหน้าเพียงครั้งต่อ Group และ export output เพียงครั้งเดียว ห้ามสร้าง output กลาง N รอบ
- Branch ที่ disabled ถูกข้ามและตรวจ Branch ถัดไป; Group ที่ disabled ถูกข้ามทั้งกลุ่ม; Layer ที่ disabled ไม่ถูก render
- Compound Branch คำนวณ Conditions ที่ enabled เท่านั้น: `all([])` และ `any([])` ต้องถือเป็น false เพื่อป้องกัน Branch ว่าง match โดยไม่ตั้งใจ
- `negate=true` กลับผลหลังตรวจ inclusive range ของ Condition นั้นแล้ว
- Else เป็น Branch ปกติที่มี Layers 0..N ได้ แต่หนึ่ง Group เปิด Else ได้ไม่เกินหนึ่ง Branch
- ช่วง Branch ที่เปิดใช้งานและซ้อนกันต้องถูกแจ้งเตือน; runtime ยังคง deterministic โดยเลือก Branch แรกตามลำดับ
- ลำดับ Layer ด้านบนใน UI หมายถึงอยู่ด้านหน้ากว่าและ export engine วาดตาม `z_index` จากหลังไปหน้า
- Overlay ID เป็น UUID-backed string ที่ไม่ซ้ำและแยกจากเลขลำดับแสดงผล; การโหลด preset ต้องซ่อม ID ที่ว่าง/ซ้ำก่อนสร้าง list/preview
- Overlay preset เป็นไฟล์ TOML มี schema version และเก็บค่าของ Text/Logo แต่ละรายการแยกกัน
- Position ใช้ preset 9 จุด พร้อม offset/margin
- Position mode มี 3 แบบ: `preset` สำหรับ dropdown, `absolute` แบบสัดส่วนหน้า และ `fixed_mm` แบบระยะจริง
- `fixed_mm` ใช้ origin `(0,0)` ที่มุมซ้ายบนของหน้าที่มองเห็น (รวม CropBox/rotation), X ไปขวาและ Y ลงล่าง; ค่าเริ่มต้นยึดมุมซ้ายบนของ overlay และ PDF ใช้ 72/25.4 pt/mm ส่วนรูปภาพใช้ convention 96/25.4 px/mm
- `anchor_mode=top_left` คือ contract หลัก; `center` เก็บไว้สำหรับ migration ของ Settings schema 3 เพื่อรักษาตำแหน่งเดิมโดยไม่เลื่อนเงียบ ๆ
- ขนาดโลโก้เลือกแยกจากตำแหน่งได้: `size_mode=percent` หรือ `mm` (`logo_width_mm`); text ใช้ point size ในโหมด physical
- ตำแหน่งและขนาดของ Layer ใน Preview ต้องตรงกับ Export ทั้ง PDF และรูปภาพ รวมถึงเมื่อหมุน: หมุนรอบจุดกึ่งกลางและวางกรอบหลังหมุน
- โหมด physical ใช้ raster renderer เดียวกันสำหรับ preview/export; ตรวจขอบทุกหน้าที่ผ่าน filter ก่อน Batch และ engine ปฏิเสธก่อนเขียนไฟล์หากเกินขอบ ไม่ย้ายพิกัดเอง
- Preset schema 4 อ่าน schema 1/2/3 ได้โดยไม่เปลี่ยนตำแหน่งเดิม; fingerprint รวม anchor, พิกัด และขนาด mm เพื่อไม่ resume ผลลัพธ์จากค่าคนละชุด
- Absolute position ใช้ anchor center ใน MVP และต้องคำนวณจากขนาดหน้าจริงของ PDF/Image แต่ละหน้า
- การคลิกเลือก overlay บน preview โดยไม่ได้ลาก ต้องไม่เปลี่ยน `preset` เป็น `absolute`
- ตำแหน่งต้องคำนวณใหม่จาก `page.rect` ของแต่ละหน้า ห้ามใช้ขนาดหน้าคงที่
- PDF/Image logo export ต้องใช้ contract เดียวกัน: resize content ก่อน rotate แล้ว anchor จาก transformed bounds
- Opacity ใช้ช่วง 0.0–1.0
- Font discovery จะอ่านจาก configured font directory
- PDF text export ต้องใช้ renderer ที่รองรับ Thai/Unicode glyphs จาก font ที่เลือกจริง ห้ามปล่อยให้ข้อความไทยกลายเป็น `????`
- Runtime resources เช่น config และ fonts ต้องโหลดได้ทั้ง source tree, editable install, package install, zip installer layout และ PyInstaller `_MEIPASS`
- Export policy ที่ไม่ต้องพึ่ง Qt เช่น settings fingerprint, resume match, output conflict และ output writeability อยู่ใน `app/mtpdflogo/application/export_policy.py`
- Batch readiness และ export preflight ต้องเป็น pure application policy ที่ test ได้โดยไม่ต้อง instantiate `QMainWindow`
- Batch export execution ต้องอยู่ใน `app/mtpdflogo/application/export_engine.py` และ Qt signal adapter อยู่ใน `app/mtpdflogo/presentation/qt_export_worker.py`
- Overlay settings-to-spec mapping ต้องอยู่ใน `app/mtpdflogo/application/overlay_mapper.py`
- Queue/readiness wording ต้องอยู่ใน `app/mtpdflogo/application/queue_state.py`
- Page Search/Regex preview ต้องอยู่ใน `app/mtpdflogo/application/page_search.py`
- Coverage gate เริ่มต้นที่ 75% พร้อม branch coverage และต้องค่อย ๆ ยกระดับเป็น 85%/90% หลังแยก orchestration tests เพิ่ม
- Smoke tests สำหรับ zip installer อยู่ใน `tests/smoke/` และต้องรันด้วย `--run-installer-smoke --no-cov` หลัง build zip
- QA evidence สำหรับ release รอบ 2026-09-05 อยู่ใน `docs/QA_TEST_REPORT_2026-09-05.md`
