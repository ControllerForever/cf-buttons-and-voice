#!/bin/bash
# End-to-end on a Linux desktop (WSLg here): the real plugin zip, the real
# Fast WoW model, a recorded line -> pasted into tests/fake_chat.py's window.
set -e
HERE=$(cd "$(dirname "$0")/.." && pwd)
T=/tmp/cfv-e2e; rm -rf $T; mkdir -p $T/plugins $T/home/.cache/cf-voice $T/settings
cd $T/plugins && python3 -c "import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall('.')" "$HERE/out/cf-voice.zip"
chmod +x $T/plugins/cf-voice/bin/runtime/bin/python3.11
cp -r "${MODEL:?set MODEL=folder of the Fast WoW model}" $T/home/.cache/cf-voice/moonshine-wow
P=$T/plugins/cf-voice
python3 "$HERE/tests/fake_chat.py" $T/chat.log 40 & CHAT=$!
for i in $(seq 50); do grep -q READY $T/chat.log 2>/dev/null && break; sleep 0.2; done
echo "fake chat: $(head -1 $T/chat.log)"
export DECKY_PLUGIN_DIR=$P DECKY_SETTINGS_DIR=$T/settings DECKY_USER_HOME=$T/home
export LD_LIBRARY_PATH=$P/bin/lib PYTHONPATH=$P/bin:$P/bin/python CFV_SYSTEM_PYTHON=/usr/bin/python3
$P/bin/runtime/bin/python3.11 -u - "$CLIP" <<'PY'
import sys, time, wave, numpy as np
sys.path[:0] = __import__("os").environ["PYTHONPATH"].split(":")
import cfvoice_service
s = cfvoice_service.Service(print)
t = time.time(); s.load_engine(); print("engine:", s.state, s.message, "%.1fs" % (time.time() - t))
with wave.open(sys.argv[1]) as f:
    a = np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32) / 32768
t = time.time(); s.hear(a); print("hear:", s.state, s.message, "| heard:", s.last_heard, "| line:", s.last_line, "%.2fs" % (time.time() - t))
PY
sleep 1; kill $CHAT 2>/dev/null || true
echo "--- fake chat got:"; cat $T/chat.log
