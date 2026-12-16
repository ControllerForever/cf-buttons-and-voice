#!/bin/bash
# Fills /out: runtime/ (Python 3.11, stdlib only), python/ (wheels), lib/ (PortAudio), licenses/.
set -euo pipefail
OUT=/out
mkdir -p $OUT/runtime/bin $OUT/runtime/lib $OUT/python $OUT/lib $OUT/licenses
# interpreter + stdlib (no tests / tkinter / pip)
cp /py/python/bin/python3.11 $OUT/runtime/bin/
cp -a /py/python/lib/libpython3.11.so* $OUT/runtime/lib/ 2>/dev/null || true
tar -C /py/python/lib --exclude='python3.11/test' --exclude='python3.11/*/tests' \
    --exclude='python3.11/idlelib' --exclude='python3.11/tkinter' --exclude='python3.11/turtledemo' \
    --exclude='python3.11/ensurepip' --exclude='python3.11/site-packages/*' --exclude='python3.11/config-3.11-*' \
    --exclude='__pycache__' -cf - python3.11 | tar -C $OUT/runtime/lib -xf -
cp /py/python/LICENSE* $OUT/licenses/ 2>/dev/null || true
# wheels, binary only, for this exact interpreter
/py/python/bin/python3.11 -m pip install --no-cache-dir --only-binary=:all: --no-compile \
    --target $OUT/python -r /requirements.txt
find $OUT/python -name '__pycache__' -prune -exec rm -rf {} + ; rm -rf $OUT/python/bin
# PortAudio (real file, no symlinks)
cp -L "$(ls /pa-build/libportaudio.so* | head -1)" $OUT/lib/libportaudio.so.2
cp /pa-src/LICENSE.txt $OUT/licenses/PortAudio-LICENSE.txt
strip --strip-unneeded $OUT/runtime/bin/python3.11 $OUT/lib/*.so* 2>/dev/null || true
# check: the bundled Python loads everything with the bundled PortAudio
cat > /tmp/check.py <<'PY'
import ctypes.util, sys
real = ctypes.util.find_library
ctypes.util.find_library = lambda n: "/out/lib/libportaudio.so.2" if n == "portaudio" else real(n)
import numpy, onnxruntime, tokenizers, sounddevice, faster_whisper, ctranslate2, onnx_asr, moonshine_voice
print("runtime ok: numpy", numpy.__version__, "onnxruntime", onnxruntime.__version__, "portaudio", sounddevice.get_portaudio_version()[1])
PY
PYTHONPATH=$OUT/python LD_LIBRARY_PATH=$OUT/lib $OUT/runtime/bin/python3.11 -I -c "import sys; sys.path.insert(0, '$OUT/python'); exec(open('/tmp/check.py').read())"
du -sh $OUT $OUT/*
