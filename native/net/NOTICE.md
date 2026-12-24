# The neural networks in osp2/bin

All of these are used under the Apache License 2.0 (see LICENSE in this folder). OSP changed their format: `convert.py` turned the published
ONNX files into `.net` files, with 16 bit or 8 bit weights, and `net.c` runs them.

| File | Made from | By |
| --- | --- | --- |
| `voice.net` | [DPDFNet](https://github.com/ceva-ip/DPDFNet), `dpdfnet2_48khz_hr.onnx` | Ceva |
| `person.net` | [voice-isolator-cpu](https://huggingface.co/Scicom-intl/voice-isolator-cpu), `10m/int8/step.onnx`, remembering 3 s instead of 10 s | Scicom, Husein Zolkepli (arXiv:2610.35272) |
| `person-id.net` | the same, `10m/int8/enroll.onnx` | Scicom, Husein Zolkepli |

The light network inside `osp_engine.dll` is RNNoise (BSD license, see `native/rnnoise/COPYING`).
