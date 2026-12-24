# PyInstaller recipe. OSP2_ONEFILE=1 makes the portable single .exe, otherwise a folder for the installer.
import importlib.metadata
import os
import re
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)

root = os.path.dirname(SPECPATH)
qr_license = [(str(f.locate()), 'licenses/qrcode') for f in importlib.metadata.files('qrcode') if 'LICENSE' in f.name.upper()]
one = os.environ.get('OSP2_ONEFILE') == '1'
now = re.search(r"__version__ = '([\d.]+)'", open(os.path.join(root, 'osp2', '__init__.py'), encoding='utf-8').read())[1]
nums = tuple(map(int, (now + '.0').split('.')))
ver = VSVersionInfo(ffi=FixedFileInfo(filevers=nums, prodvers=nums), kids=[
    StringFileInfo([StringTable('040904B0', [StringStruct('FileDescription', 'OSP 2 soundboard'), StringStruct('ProductName', 'OSP 2'),
                                             StringStruct('FileVersion', now), StringStruct('ProductVersion', now)])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
a = Analysis([os.path.join(root, 'packaging', 'start.py')], pathex=[root],
             datas=[(os.path.join(root, 'osp2', 'ui'), 'osp2/ui'), (os.path.join(root, 'native', 'rnnoise', 'COPYING'), 'licenses/RNNoise'), (os.path.join(root, 'native', 'net', 'LICENSE'), 'licenses/networks'), (os.path.join(root, 'native', 'net', 'NOTICE.md'), 'licenses/networks'), (os.path.join(root, 'LICENSE'), 'licenses/OSP2'), (os.path.join(root, 'THIRD_PARTY.md'), 'licenses'),
                    *[(os.path.join(root, 'osp2', 'bin', f), 'osp2/bin') for f in ('voice.net', 'person.net', 'person-id.net')], *qr_license], binaries=[(os.path.join(root, 'osp2', 'bin', 'osp_engine.dll'), 'osp2/bin')],
             excludes=['tkinter', 'scipy', 'numba', 'PIL', 'pandas', 'matplotlib', 'IPython', 'pytest', 'PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'qtpy',
                       'gi', 'cefpython3', 'cryptography', 'pydub', 'torch', 'pygame', 'gevent', 'greenlet', 'tornado', 'psycopg2', 'psutil', 'yaml', 'ujson', 'zope', 'markupsafe', 'jinja2',
                       'charset_normalizer', 'requests', 'uvicorn', 'aiohttp', 'twisted', 'eventlet', 'waitress', 'cherrypy', 'cheroot', '_testcapi', '_testinternalcapi', 'win32com', 'pythoncom', 'pywintypes', 'lxml', 'setuptools', 'pkg_resources'])
a.binaries = [b for b in a.binaries if 'portaudio64bit-asio' not in b[0]]
a.datas = [x for x in a.datas if 'portaudio64bit-asio' not in x[0]]
pyz = PYZ(a.pure)
opt = dict(name='OSP2', console=False, upx=False, icon=os.path.join(root, 'osp2', 'ui', 'icon.ico'), version=ver)
if one:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, **{**opt, 'name': 'OSP2-Portable'})
else:
    exe = EXE(pyz, a.scripts, exclude_binaries=True, **opt)
    coll = COLLECT(exe, a.binaries, a.datas, upx=False, name='app')
