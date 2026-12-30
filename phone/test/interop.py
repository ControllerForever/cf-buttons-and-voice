"""The app's own Kotlin connection code (on this PC's Java) against the real cf_phone.py: finding each other by
broadcast, the six digits, sound, coming back, being removed."""
import json, os, queue, subprocess, sys, tempfile, threading, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import cf_phone
from test_phone import Host, until

java, cp = sys.argv[1:3]
subprocess.run([java, "-cp", cp, "CoreTestKt"], check=True)
p = subprocess.Popen([java, "-cp", cp, "CoreTestKt", "47519"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1)
lines = queue.Queue()
threading.Thread(target=lambda: [lines.put(l.rstrip("\n")) for l in p.stdout], daemon=True).start()


def hear(start, seconds=12):
    end = time.time() + seconds
    while True:
        line = lines.get(timeout=max(0.01, end - time.time()))
        if line.startswith(start):
            return line[len(start):].strip()


def say(*a):
    p.stdin.write(" ".join(map(str, a)) + "\n")


def got(t):
    while True:
        m = json.loads(hear("got"))
        if m["t"] == t:
            return m


with tempfile.TemporaryDirectory() as d:
    host = Host()
    link = cf_phone.Link(d, host, name="My PC", port=47519)
    try:
        assert hear("port") == "47519"
        link.pair()
        say("pairing", 1)
        digits = hear("digits")
        assert until(lambda: link.pairing()["digits"]) and link.pairing()["digits"] == digits, digits
        link.answer(True)
        say("same", 1)
        assert hear("connected") == "My PC"
        assert got("state")["wow"] == "front"
        print("found by broadcast, same digits (%s), connected" % digits)
        say("send", json.dumps({"t": "line", "n": 1, "channel": "guild", "text": "h\u00e9llo \U0001F600"}))
        assert got("done")["n"] == 1 and host.did == ["/g h\u00e9llo \U0001F600"], host.did
        say("send", json.dumps({"t": "talk", "channel": "say", "check": True}))
        for _ in range(50):
            say("sound", 3200)
        say("send", json.dumps({"t": "talk_end"}))
        assert got("heard")["text"] == "On my way"
        assert host.sound == bytes(i % 7 for i in range(3200)) * 50, len(host.sound)
        print("a line, 5 s of sound, the words back")
        say("stop")
        hear("lost")
        assert until(lambda: not link.phones()[0]["on"])
        say("start")
        t = time.time()
        hear("connected", 20)
        print("back by itself after %.1f s" % (time.time() - t))
        link.forget(link.phones()[0]["id"])
        told = [lines.get(timeout=12), lines.get(timeout=12)]  # (in either order)
        while not (any(l.startswith("lost") for l in told) and any(l.startswith("trouble") and "again" in l for l in told)):
            told.append(lines.get(timeout=12))
        # another PC with the same name and id, but its own key: not let in
        say("pairing", 0)
        time.sleep(0.3)
        other = cf_phone.Link(tempfile.mkdtemp(), Host(), name="My PC", port=47519)
        other.pair()
        other.call("127.0.0.1")
        time.sleep(3)
        assert other.pairing()["digits"] is None and other.phones() == []
        other.stop()
        print("removed, and a stranger gets nothing")
    finally:
        link.stop()
        p.kill()
        time.sleep(0.2)
