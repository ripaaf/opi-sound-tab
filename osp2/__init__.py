"""OSP 2 - OpiSoundTab: soundboard, voice studio and mixer."""
__version__ = '3.3.1'

import os

os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')  # numpy would reserve 480 MB for matrix work that OSP never does
