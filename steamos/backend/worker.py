"""The plugin's worker, run by the bundled Python 3.11 (bin/runtime).

Talks to main.py with one JSON object per line: requests on stdin
({"id", "method", "args"}), answers on stdout ({"id", "result"} / {"id", "error"}).
Everything else (logs) goes to stderr.
"""
import json
import os
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
proto = sys.stdout
sys.stdout = sys.stderr  # (only protocol lines on the real stdout)


def log(text):
    sys.stderr.write("%s\n" % text)
    sys.stderr.flush()


def main():
    import cfvoice_service
    out_lock = threading.Lock()

    def reply(obj):
        with out_lock:
            proto.write(json.dumps(obj) + "\n")
            proto.flush()

    # (events for the panel: a line typed, a language ready - main.py passes them to decky.emit)
    svc = cfvoice_service.Service(log, emit=lambda event, *args: reply({"event": event, "args": list(args)}))
    methods = {"get_status": svc.status, "set_config": svc.set_config, "start_capture": svc.start_capture,
               "set_button": svc.set_button, "remove_button": svc.remove_button, "mic_test": svc.mic_test,
               "try_it": svc.try_it, "check_update": svc.check_update,
               "phone_do": svc.phone_do}
    reply({"ready": True})
    svc.start()
    for line in sys.stdin:
        try:
            req = json.loads(line)
        except ValueError:
            continue
        fn = methods.get(req.get("method"))
        try:
            if fn is None:
                raise ValueError("unknown method %r" % req.get("method"))
            reply({"id": req.get("id"), "result": fn(*req.get("args", []))})
        except Exception as err:
            reply({"id": req.get("id"), "error": str(err)})
    svc.stop()


if __name__ == "__main__":
    if "--check" in sys.argv:
        import deck_audio  # noqa: F401  (first: points sounddevice at the bundled PortAudio)
        import numpy, onnxruntime, tokenizers, sounddevice  # noqa: F401
        import faster_whisper, ctranslate2, onnx_asr, moonshine_voice  # noqa: F401  (the other languages' engines)
        import cf_moonwow, cf_voice, cf_backbuttons_core, cf_phone, deck_input, deck_inject  # noqa: F401
        print("ok")
        sys.exit(0)
    main()
