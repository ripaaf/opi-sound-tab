"""Development only: serves the interface in a normal browser with the real engine behind it.

python tests/devserver.py [port] [data folder], then open the address it prints. Only this computer can connect.
"""
import sys
import threading
from pathlib import Path

root = Path(__file__).parent.parent
sys.path.insert(0, str(root))
from osp2.app import App, Bridge
from osp2.server import Hub

port = int(sys.argv[1]) if len(sys.argv) > 1 else 8931
hub = Hub(root / 'osp2' / 'ui', token='dev', port=port)
app = App(sys.argv[2] if len(sys.argv) > 2 else None, hub=hub)
hub.attach(app, Bridge(app))
print(hub.url, flush=True)
try:
    threading.Event().wait()
finally:
    app._close()
