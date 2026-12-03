"""Write the Windows version resource for the .exe from i369.__version__."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from i369 import APP_NAME, COMPANY, __version__  # noqa: E402

v = tuple(int(x) for x in __version__.split(".")) + (0,)
text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={v}, prodvers={v}),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', '{COMPANY}'),
    StringStruct('FileDescription', '{APP_NAME}'),
    StringStruct('FileVersion', '{__version__}'),
    StringStruct('ProductName', '{APP_NAME}'),
    StringStruct('ProductVersion', '{__version__}'),
    StringStruct('LegalCopyright', '{COMPANY}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)
"""
with open(os.path.join(os.path.dirname(__file__), "version_info.txt"), "w") as f:
    f.write(text)
print(__version__)
