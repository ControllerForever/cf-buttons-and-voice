"""CF Voice - Decky Loader plugin entry (Decky's own Python; standard library only).

Decky's Python can't load our speech libraries (numpy, onnxruntime), so this
starts the plugin's own bundled Python 3.11 (bin/runtime) running
bin/worker.py, and passes the panel's calls to it as JSON lines. (The same
split Decktation uses.)
"""
import asyncio
import itertools
import json
import os
import signal
import subprocess
import threading

import decky  # provided by Decky Loader

PLUGIN = os.environ.get("DECKY_PLUGIN_DIR", os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(PLUGIN, "bin")


def _env():
    env = {k: v for k, v in os.environ.items()
           if not (k.startswith("_PYI_") or k.startswith("PYTHON") or k == "LD_LIBRARY_PATH")}
    if os.environ.get("LD_LIBRARY_PATH_ORIG"):
        env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH_ORIG"]
    lib = os.path.join(BIN, "lib")
    env["LD_LIBRARY_PATH"] = lib + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
    env["PYTHONPATH"] = os.pathsep.join([BIN, os.path.join(BIN, "python")])
    env["CFV_SYSTEM_PYTHON"] = "/usr/bin/python3"
    return env


class Plugin:
    proc = None
    ids = itertools.count(1)
    waiting = {}
    lock = threading.Lock()

    async def _main(self):
        py = os.path.join(BIN, "runtime", "bin", "python3.11")
        self.proc = subprocess.Popen([py, "-u", os.path.join(BIN, "worker.py")], cwd=BIN, env=_env(),
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, bufsize=1, start_new_session=True)
        ready = asyncio.get_running_loop().create_future()
        loop = asyncio.get_running_loop()

        def read_out():
            for line in self.proc.stdout:
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if msg.get("event"):
                    asyncio.run_coroutine_threadsafe(decky.emit(msg["event"], *msg.get("args", [])), loop)
                    continue
                if msg.get("ready"):
                    loop.call_soon_threadsafe(lambda: ready.done() or ready.set_result(True))
                    continue
                fut = self.waiting.pop(msg.get("id"), None)
                if fut:
                    loop.call_soon_threadsafe(fut.set_result, msg)

        def read_err():
            for line in self.proc.stderr:
                decky.logger.info(line.rstrip())

        threading.Thread(target=read_out, daemon=True).start()
        threading.Thread(target=read_err, daemon=True).start()
        try:
            await asyncio.wait_for(ready, 30)
            decky.logger.info("CF Voice worker ready")
        except asyncio.TimeoutError:
            decky.logger.error("CF Voice worker didn't start")

    async def _call(self, method, *args, timeout=15):
        if not self.proc or self.proc.poll() is not None:
            return {"error": "the voice worker isn't running"}
        fut = asyncio.get_running_loop().create_future()
        rid = next(self.ids)
        self.waiting[rid] = fut
        with self.lock:
            self.proc.stdin.write(json.dumps({"id": rid, "method": method, "args": list(args)}) + "\n")
            self.proc.stdin.flush()
        try:
            msg = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            self.waiting.pop(rid, None)
            return {"error": "timed out"}
        return msg

    async def get_status(self):
        return await self._call("get_status")

    async def set_config(self, key, value):
        return await self._call("set_config", key, value)

    async def start_capture(self, index=None):
        return await self._call("start_capture", index)

    async def set_button(self, index, channel):
        return await self._call("set_button", index, channel)

    async def remove_button(self, index):
        return await self._call("remove_button", index)

    async def mic_test(self):
        return await self._call("mic_test")

    async def try_it(self):
        return await self._call("try_it")

    async def check_update(self):
        return await self._call("check_update", timeout=20)

    async def phone_do(self, what, value=None):
        return await self._call("phone_do", what, value)

    async def _unload(self):
        p = self.proc
        if not p:
            return
        try:
            p.stdin.close()
            p.wait(5)
        except Exception:
            try:
                os.killpg(p.pid, signal.SIGTERM)
                p.wait(3)
            except Exception:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except Exception:
                    pass
