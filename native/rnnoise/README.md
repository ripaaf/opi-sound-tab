RNNoise by Jean-Marc Valin and others, BSD licence (see COPYING). Source: https://github.com/xiph/rnnoise commit 70f1d25.

- The C files are unchanged, except for `denoise.c`: `rnnoise_process_whisper` calls `../whisper.h`, which keeps whispers. Training tools and the ARM code are left out.
- `model.bin` holds the weights of `rnnoise_data-0a8755f8e2d834eff6a54714ecc7d75f9932e845df35f8b59bc52a7cfe6e8b37.tar.gz` from https://media.xiph.org/rnnoise/models/, written with `write_weights.c`. The float copies of weights that also exist as int8 are left out to keep the file small.
- `rnnoise_data.c` holds only the small loader from that package.
