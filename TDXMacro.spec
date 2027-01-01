# pyinstaller TDXMacro.spec
from PyInstaller.utils.hooks import collect_data_files

a = Analysis(
    ["run.py"],
    datas=collect_data_files("rapidocr_onnxruntime"),
    hiddenimports=["pynput.keyboard._win32", "pynput.mouse._win32"],
    excludes=["tkinter", "matplotlib", "pytest", "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick"],
)
# Không nén UPX: exe nén UPX hay bị phần mềm diệt virus báo nhầm.
exe = EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, name="TDXMacro", console=False, upx=False)
