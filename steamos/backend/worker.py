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
    svc = cfvoice_service.Service(log)
    out_lock = threading.Lock()

    def reply(obj):
        with out_lock:
            proto.write(json.dumps(obj) + "\n")
            proto.flush()

    methods = {"get_status": svc.status, "set_config": svc.set_config, "start_capture": svc.start_capture}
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
        import numpy, onnxruntime, tokenizers, sounddevice  # noqa: F401
        import cf_moonwow, cf_voice, cf_backbuttons_core, deck_input, deck_inject  # noqa: F401
        print("ok")
        sys.exit(0)
    main()
