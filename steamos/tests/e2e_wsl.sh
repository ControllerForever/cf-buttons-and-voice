#!/bin/bash
# End-to-end on a Linux desktop (WSLg here): the real plugin zip and its runtime,
# the real speech engines, recorded lines "spoken" through a talk button press
# -> pasted into tests/fake_chat.py's window. English (Fast WoW) and Dutch
# (Parakeet), with a language switch in between, like a player would.
#   MODELS=<a models folder with moonshine-wow + hf/> EN=<en wav> NL=<nl wav> bash tests/e2e_wsl.sh
set -e
HERE=$(cd "$(dirname "$0")/.." && pwd)
T=/tmp/cfv-e2e; rm -rf $T; mkdir -p $T/plugins $T/home/.cache $T/settings $T/models
cd $T/plugins && python3 -c "import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall('.')" "$HERE/out/cf-voice.zip"
chmod +x $T/plugins/cf-voice/bin/runtime/bin/python3.11
for m in "${MODELS:?set MODELS}"/*; do ln -s "$m" $T/models/; done
P=$T/plugins/cf-voice
python3 "$HERE/tests/fake_chat.py" $T/chat.log 240 & CHAT=$!
for i in $(seq 50); do grep -q READY $T/chat.log 2>/dev/null && break; sleep 0.2; done
echo "fake chat: $(head -1 $T/chat.log)"
export DECKY_PLUGIN_DIR=$P DECKY_SETTINGS_DIR=$T/settings DECKY_USER_HOME=$T/home CFV_MODELS_DIR=$T/models
export LD_LIBRARY_PATH=$P/bin/lib PYTHONPATH=$P/bin:$P/bin/python CFV_SYSTEM_PYTHON=/usr/bin/python3
$P/bin/runtime/bin/python3.11 -u - "${EN:?set EN}" "${NL:?set NL}" <<'PY'
import sys, time, wave, numpy as np
sys.path[:0] = __import__("os").environ["PYTHONPATH"].split(":")
import cfvoice_service

def wav(p):
    with wave.open(p) as f:
        return np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32) / 32768

events = []
s = cfvoice_service.Service(print, emit=lambda e, *a: (events.append((e,) + a), print("EVENT", e, a)))
s.cfg.update(send=True, grace=0, volume="off")
print("version", cfvoice_service.core.VERSION, "| language", s.cfg["language"], "| engine", s.cfg["engine"])
s.start()
class Fake:
    def start(self): pass
    def stop(self): pass
    def close(self): pass
s.voice._open = lambda mic: (setattr(s.voice, "rate", 16000), Fake())[1]  # (no mic in WSL: the clip goes in)

def wait_ready(limit=240):
    t = time.time()
    while not s.ready() and time.time() - t < limit:
        time.sleep(0.3)
    time.sleep(0.6)
    print("ready:", s.ready(), s.state, "|", s.message, "| %.1fs" % (time.time() - t))

def speak(clip, button=("L4",)):
    a = wav(clip)
    s.on_held(set(button)); time.sleep(0.05)
    s.voice.chunks = [a]
    time.sleep(0.6)
    t = time.time(); s.on_held(set())
    while s.state == "thinking" and time.time() - t < 60:
        time.sleep(0.05)
    time.sleep(1.2)
    print("heard:", repr(s.last_heard), "| line:", repr(s.last_line), "|", s.message)

time.sleep(1); wait_ready(); speak(sys.argv[1])
print("--- switch to Nederlands")
s.set_config("language", "nl"); print("engine picked:", s.cfg["engine"])
s.set_config("engine", "parakeet")
wait_ready(); time.sleep(0.5)
print("announce events:", [e for e in events if e[0] == "cfv_lang"])
speak(sys.argv[2])
print("--- second talk button, whisper target, wait 1 s before sending")
s.cfg["buttons"].append({"combo": ["L1", "R1"], "channel": "target"}); s.rebuild_combos()
s.cfg.update(grace=1)
speak(sys.argv[2], ("L1", "R1"))
time.sleep(1.5)
print("--- 3.10: Dutch typed in English (live translation), casual, digits, a swap")
s.cfg.update(grace=0)
s.set_config("translate", "en"); s.set_config("style", "casual"); s.set_config("swaps", ["you = ya"])
print("engine for translation:", s.status()["engine_used"])
wait_ready(); speak(sys.argv[2])
s.set_config("translate", ""); s.set_config("style", "normal")
time.sleep(1.5)
print("status keys:", sorted(s.status()))
print("lines shown:", [e[1] for e in events if e[0] == "cfv_line"])
PY
sleep 1; kill $CHAT 2>/dev/null || true
echo "--- fake chat got:"; cat $T/chat.log
