"""main.py (Decky side) -> worker, with a stand-in `decky` module. Run with Decky-like Python 3.14."""
import asyncio, os, sys, types, json
P = sys.argv[1]
os.environ.update(DECKY_PLUGIN_DIR=P, DECKY_SETTINGS_DIR=sys.argv[2], DECKY_USER_HOME=sys.argv[3])
fake = types.ModuleType("decky")
class L:
    def info(self, m): print("  log:", m)
    error = warning = info
fake.logger = L()
sys.modules["decky"] = fake
sys.path.insert(0, P)
import main  # noqa: E402

async def run():
    p = main.Plugin()
    await p._main()
    s = await p.get_status(); print("status:", s["result"]["state"], "| buttons", s["result"]["config"]["buttons"], "| channels", len(s["result"]["channels"]))
    print("set_config:", await p.set_config("marks", False))
    print("bad key:", await p.set_config("nope", 1))
    print("capture:", await p.start_capture()); print("state:", (await p.get_status())["result"]["state"], (await p.get_status())["result"]["controllers"])
    for _ in range(30):
        s = (await p.get_status())["result"]
        if s["state"] in ("ready", "error"): break
        await asyncio.sleep(0.5)
    print("after load:", s["state"], s["message"][:90])
    await p._unload(); print("unloaded, worker exit:", p.proc.returncode)
    print("saved:", json.load(open(os.path.join(sys.argv[2], "cf_voice.json")))["marks"])

asyncio.run(run())
