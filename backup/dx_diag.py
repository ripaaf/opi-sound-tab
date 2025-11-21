# device_diag.py
import sounddevice as sd
import json
from pprint import pprint

def diag():
    try:
        print("sounddevice version:", sd.__version__)
    except Exception:
        print("sounddevice import ok (no version available)")

    try:
        print("\n=== Host APIs ===")
        pprint(sd.query_hostapis())
    except Exception as e:
        print("query_hostapis failed:", e)

    try:
        print("\n=== All devices (indexed) ===")
        devices = sd.query_devices()
        for i, d in enumerate(devices):
            print(i, d.get('name'), "in:", d.get('max_input_channels'), "out:", d.get('max_output_channels'))
    except Exception as e:
        print("query_devices failed:", e)

    try:
        print("\n=== Default device setting (sd.default.device) ===")
        print(sd.default.device)
    except Exception as e:
        print("reading sd.default.device failed:", e)

    try:
        print("\n=== Default output device from sounddevice (if available) ===")
        try:
            idx = sd.default.device if isinstance(sd.default.device, int) else (sd.default.device[1] if sd.default.device else None)
        except Exception:
            idx = None
        if idx is not None:
            try:
                print("Index:", idx, "Device info:", sd.query_devices(idx))
            except Exception as e:
                print("query_devices(index) failed:", e)
        else:
            print("No default index available.")
    except Exception as e:
        print("Error reading default output info:", e)

if __name__ == "__main__":
    diag()