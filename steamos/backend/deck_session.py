"""The player's desktop session, seen from Decky's root process.

Decky runs plugins outside the player's session, so the microphone (PipeWire)
and the game's display (gamescope's Xwayland) have to be found by hand.
"""
import glob
import os
import pwd


def session_user():
    """(uid, gid, home, name) of the player (the owner of DECKY_USER_HOME, else the first /run/user)."""
    home = os.environ.get("DECKY_USER_HOME")
    uids = []
    if home and os.path.isdir(home):
        uids.append(os.stat(home).st_uid)
    if os.environ.get("SUDO_UID"):
        uids.append(int(os.environ["SUDO_UID"]))
    for d in sorted(glob.glob("/run/user/*")):
        try:
            uid = int(os.path.basename(d))
        except ValueError:
            continue
        if uid:
            uids.append(uid)
    if not os.geteuid():
        pass
    else:
        uids.insert(0, os.geteuid())
    for uid in uids:
        try:
            pw = pwd.getpwuid(uid)
        except KeyError:
            continue
        return uid, pw.pw_gid, pw.pw_dir, pw.pw_name
    return None


def runtime_dir(uid):
    d = "/run/user/%d" % uid
    return d if os.path.isdir(d) else None


def audio_env(uid):
    """Env for PortAudio to reach the player's PipeWire (set before sounddevice loads)."""
    d = runtime_dir(uid)
    if not d:
        return {}
    env = {"XDG_RUNTIME_DIR": d, "PIPEWIRE_RUNTIME_DIR": d}
    if os.path.exists(os.path.join(d, "pulse", "native")):
        env["PULSE_SERVER"] = "unix:" + os.path.join(d, "pulse", "native")
    return env


def game_display(uid):
    """The X display the game is on: :1 in Game Mode (gamescope), else :0 / $DISPLAY."""
    d = runtime_dir(uid) or ""
    if glob.glob(os.path.join(d, "gamescope-*")) and os.path.exists("/tmp/.X11-unix/X1"):
        return ":1"
    if os.environ.get("DISPLAY"):
        return os.environ["DISPLAY"]
    if os.path.exists("/tmp/.X11-unix/X0"):
        return ":0"
    return None


def user_env(user):
    """A clean environment for helpers run as the player (clipboard, keys)."""
    uid, gid, home, name = user
    env = {"HOME": home, "USER": name, "LOGNAME": name, "PATH": "/usr/bin:/bin"}
    d = runtime_dir(uid)
    if d:
        env["XDG_RUNTIME_DIR"] = d
    disp = game_display(uid)
    if disp:
        env["DISPLAY"] = disp
    xauth = os.path.join(home, ".Xauthority")
    if os.path.exists(xauth):
        env["XAUTHORITY"] = xauth
    return env
