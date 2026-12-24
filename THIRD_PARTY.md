# What OSP 2 is made of

OSP 2 itself is under the [MIT License](LICENSE). It contains these parts of other open source projects:

| Part | Licence | Used for |
| --- | --- | --- |
| [Python](https://www.python.org) and its standard library (with OpenSSL, libffi, bzip2, xz) | PSF and their own open source licences | runs the app |
| [NumPy](https://numpy.org) (with OpenBLAS) | BSD 3-Clause | numbers |
| [python-sounddevice](https://python-sounddevice.readthedocs.io) with [PortAudio](https://www.portaudio.com) | MIT | list of sound devices |
| [python-soundfile](https://python-soundfile.readthedocs.io) with [libsndfile](https://libsndfile.github.io/libsndfile/) | BSD 3-Clause, LGPL 2.1 | sound files |
| [keyboard](https://github.com/boppreh/keyboard) | MIT | hotkeys |
| [pywebview](https://pywebview.flowrl.com), [bottle](https://bottlepy.org), [proxy_tools](https://github.com/jtushman/proxy_tools) | BSD 3-Clause, MIT, MIT | the window |
| [Python.NET](https://pythonnet.github.io), [clr-loader](https://github.com/pythonnet/clr-loader), [cffi](https://cffi.readthedocs.io), [pycparser](https://github.com/eliben/pycparser) | MIT, MIT, MIT-0, BSD 3-Clause | the window |
| [Microsoft WebView2 SDK](https://www.nuget.org/packages/Microsoft.Web.WebView2) (comes with pywebview) | Microsoft, BSD style | shows the page with the WebView2 that is part of Windows |
| [qrcode](https://github.com/lincolnloop/python-qrcode) | BSD | QR code for the phone |
| [RNNoise](https://github.com/xiph/rnnoise) | BSD 3-Clause | small noise network, in `native/rnnoise` |
| [DPDFNet](https://github.com/ceva-ip/DPDFNet) | Apache 2.0 | voice isolation, see `native/net/NOTICE.md` |
| [voice-isolator-cpu](https://huggingface.co/Scicom-intl/voice-isolator-cpu) | Apache 2.0 | Only my voice, see `native/net/NOTICE.md` |
| [PyInstaller](https://pyinstaller.org) start program | GPL 2 with an exception that allows any use | packs the app |
| Microsoft C runtime | system library | needed by the parts above |

Not part of OSP 2: **VB-CABLE** by [VB-Audio](https://www.vb-cable.com), donationware. OSP downloads it from its maker, and only when the user asks for a virtual cable. **ffmpeg** is used for rare file types if the user installed it.
