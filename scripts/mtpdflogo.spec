# PyInstaller spec for the portable folder; build-portable.bat runs it.
from pathlib import Path

project_root = Path(SPECPATH).parent
app_root = project_root / "app"
resource_root = app_root / "mtpdflogo" / "resources"

a = Analysis(
    [str(app_root / "mtpdflogo" / "__main__.py")],
    pathex=[str(app_root)],
    binaries=[],
    datas=[
        (str(resource_root / "assets"), "app/assets"),
        (str(resource_root / "config"), "config"),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MTPDFLogo",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)
# One folder, not one file: nothing is unpacked to the computer's temporary folder.
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="MTPDFLogo")
