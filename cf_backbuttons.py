"""CF Buttons and Voice (was CF Back Buttons): turns controller back buttons into keys WoW doesn't use
(F13 - F24), so Controller Forever's back button setup can take them.

Run it, press Add Back Button, press the back button, pick a key. Keep it
open while you play (minimised is fine). In WoW: Controller Forever >
Back Buttons > set up L4 / R4..., press the back button: it comes in as
the key.

  python cf_backbuttons.py          the window
  python cf_backbuttons.py --list   lists controllers and their buttons, sends nothing
  python cf_backbuttons.py --rawscan 15 out.txt   raw HID scan: press back buttons, see which bits change
"""
import os
import queue
import sys
import threading
import time

# read the controller while WoW has focus, not only this window
os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

import cf_backbuttons_core as core

APP_NAME = "CF Buttons and Voice"
VERSION = core.VERSION  # (shared with the Steam Deck plugin)


class Pads(threading.Thread):
    """Reads every controller (SDL, through pygame) on its own thread.
    Messages to the window go in self.out."""

    def __init__(self, config, send):
        super().__init__(daemon=True)
        import cf_binds
        self.mapper = cf_binds.Binds(config, send)  # (3.11: tap / long / double / chords / toggle)
        self.send = send
        self.voice = None  # set by the window (cf_voice.Voice)
        self.pending_send = None  # a line waiting its grace period before Enter
        self.pending_line = ""
        self.tap_or_hold = core.TapOrHold()
        self.latch = core.Latch()  # (3.20: listening since a press, until the next one)
        self.skip_up = False  # (the release of the press that ended it)
        self.waiting = core.WaitingLine()  # a line left in chat: the next talk press sends it
        self.chat_keys_from = None  # (the waiting line whose Enter / Escape presses are being read)
        self.opening = None  # (3.15: the thread that is opening chat right now)
        self.b_letters = 0  # (3.15: B threw a line away: that many letters go once B is up)
        self.late = False  # (3.15: chat opens only once there are words)
        self.talking = None  # (guid, button, entry) of the talk button held
        self.cancel_until = 0
        self.keys_held = set()  # (keyboard keys held, for keyboard talk buttons)
        self.hook = None  # (cf_keyhook.KeyHook: keeps typing talk keys out of the game)
        self.learn_armed = False
        self.out = queue.Queue()
        self.devices = {}  # instance id -> {"guid", "name", "by_index", "joy"}
        self.learning = False
        self.stopping = False
        self.lock = threading.Lock()
        self.mirror = None         # (3.11: cf_mirror.Mirror while the virtual controller is on)
        self.virtual_ids = set()   # (its own joystick ids: never read back)
        self.claimed_at = None
        self.asleep = False        # (3.11 Open with WoW: no WoW running = buttons and keys do nothing)
        self.gyro_held = False     # (3.11: the gyro button held / toggled on)
        self.gyro_toggled = False
        import cf_hush
        self.hush = cf_hush.Hush(send)  # (3.13: mutes you in Discord while listening)
        import cf_return
        self.back_to_wow = cf_return.Return(lambda: self.mapper.config, lambda text: self.out.put(("overlay", text)))

    def run(self):
        import pygame
        try:
            pygame.display.init()  # (the event queue needs it; no window is made)
            pygame.joystick.init()
            try:
                from pygame._sdl2 import controller as sdl_controller
                sdl_controller.init()
            except Exception:
                sdl_controller = None
        except Exception as err:
            self.out.put(("error", "Couldn't read controllers: %s" % err))
            return
        while not self.stopping:
            self.follow_hush()
            with self.lock:
                busy = self.mapper.busy()
            # (3.11: keys acting as modifiers on the virtual pad are looked at every 5 ms)
            fast = self.mirror is not None and self.mirror.on()
            # (3.12.2: while a talk key is being added, or one is set: every 15 ms, for quick taps)
            keys = self.learning or core.keyboard_talk_keys(self.mapper.config)
            event = pygame.event.wait(5 if fast else 8 if busy else 15 if keys else 50)
            with self.lock:
                for key in self.mapper.tick(time.monotonic()):
                    self.out.put(("press", "", "", key))
            # (10-20: F keys - a paddle iCUE sends as a key - as talk buttons,
            # read at most 20 times a second)
            try:
                self.poll_keys()
            except Exception as err:
                self.out.put(("error", "keys: %s" % err))
            if event.type == pygame.NOEVENT:
                continue
            try:
                self.handle(pygame, sdl_controller, event)
            except Exception as err:  # one bad event never stops the app
                self.out.put(("error", str(err)))
        with self.lock:
            self.mapper.release_all()
        self.hush.close()
        pygame.quit()

    def follow_hush(self):
        try:
            c = self.mapper.config
            self.hush.follow(bool(c.get("talk_hush")) and not self.asleep, c.get("talk_hush_key"),
                             self.voice is not None and self.voice.held)
        except Exception as err:
            self.out.put(("error", "Discord mute: %s" % err))

    def poll_keys(self):
        """Keyboard keys (and mouse side buttons) held now (Windows, read
        only): learning a talk button, or keyboard talk buttons going down /
        up. (12-16: any key, not just F1 - F24; keys that type are kept out of
        the game by cf_keyhook while they're talk buttons.)"""
        if sys.platform != "win32":
            return
        import ctypes
        self.watch_chat_keys(ctypes.windll.user32)
        learning = self.learning in ("talk", "button", "wizard")
        if self.hook is None:
            import cf_keyhook
            self.hook = cf_keyhook.KeyHook()
            self.hook.start()
        if not learning and self.hook.learning:
            self.hook.learn(False)
        if self.asleep and not learning:
            if self.hook.watch or self.hook.watch_any:
                self.hook.set_watch(set())
                self.hook.set_watch_any(set())
            self.keys_held = set()
            return
        config = self.mapper.config
        talk_keys = core.keyboard_talk_keys(config)
        # (3.11, owner: iCUE sends a Scuf paddle as a KEY - "a KEYBOARD press first then the
        # CONTROLLER modifier of choice") keys acting as LT / RT / LT + LB... on the virtual pad
        acts = {b["button"]: b for b in config.get("buttons", [])
                if b.get("guid") == core.KEYBOARD and b.get("acts") and isinstance(b.get("button"), int)}
        mirror_on = self.mirror is not None and self.mirror.on()
        swallow = set() if learning else set(vk for vk in talk_keys if core.key_is_swallowed(vk))
        if swallow != set(self.hook.watch):
            self.hook.set_watch(swallow)
        # (montholdpickle: Steam Input sends a trackpad's Numpad 7 the way a program does, so the press
        # that sends the line typed a 7 too: typing talk keys are held back whoever sends them)
        swallow_any = swallow | (set() if learning or not mirror_on else set(acts))
        if swallow_any != set(self.hook.watch_any):
            self.hook.set_watch_any(swallow_any)
        watch = list(core.TALK_KEYS) if learning else list(talk_keys) + list(acts)
        if not watch and not self.keys_held:
            return
        user32 = ctypes.windll.user32
        now = set(vk for vk in watch if user32.GetAsyncKeyState(vk) & 0x8000) | self.hook.held()
        if learning and not self.learn_armed:
            # (keys already down when learning started - the Enter or Space
            # that pressed the Add button - don't count)
            self.learn_armed = True
            self.keys_held = now
            self.hook.learn(True)
            return
        if learning:
            # (3.12.2: a tap too short to be seen held; a key held since before only repeats)
            now |= self.hook.take_tapped() & set(core.TALK_KEYS)
        if not learning:
            self.learn_armed = False
        downs, ups = core.key_changes(self.keys_held, now)
        self.keys_held = now
        for vk in downs:
            if learning and self.learning in ("button", "wizard") and not core.key_is_paddle_key(vk):
                continue  # (a letter typed meanwhile is never a paddle)
            if learning:
                target = self.learning
                self.learning = False
                self.learn_armed = False
                name = core.key_name(vk)
                core.note("learned the %s key %s" % ("talk" if target == "talk" else "back button", name))
                self.out.put(("learned", core.KEYBOARD, "Mouse" if vk in core.MOUSE_KEYS else "Keyboard", vk,
                              "key" if core.key_is_spare(vk) or not core.key_is_swallowed(vk) else "typing",
                              name, target, "none"))
                return
            if vk in acts:
                if mirror_on:
                    self.mirror.hold((core.KEYBOARD, vk), acts[vk]["acts"], True)
                self.out.put(("held", core.KEYBOARD, "Keyboard", vk, True))
                continue
            talk = core.is_talk(config, core.KEYBOARD, vk) if self.voice is not None else None
            if talk:
                self.talking = (core.KEYBOARD, vk, talk)
                self.talk(config, True, talk.get("channel", "default"))
        for vk in ups:
            if vk in acts:
                if self.mirror is not None:
                    self.mirror.hold((core.KEYBOARD, vk), acts[vk]["acts"], False)
                self.out.put(("held", core.KEYBOARD, "Keyboard", vk, False))
                continue
            if self.talking and self.talking[0] == core.KEYBOARD and self.talking[1] == vk:
                talk = self.talking[2]
                self.talking = None
                self.talk(config, False, talk.get("channel", "default"))

    def watch_chat_keys(self, user32):
        """While a line waits in chat: Enter or Escape pressed by hand means it's sent or gone.
        (3.20) Listening after one press: Escape cancels it."""
        at = self.waiting.at or self.latch.at
        if at is None:
            return
        # (bit 1: pressed since the last look, so a quick tap isn't missed)
        pressed = [user32.GetAsyncKeyState(vk) & 0x8001 for vk in (0x0D, 0x1B)]
        if self.chat_keys_from != at:
            self.chat_keys_from = at  # (the first look only forgets older presses, our own Enter too)
        elif self.latch.at is not None:
            if pressed[1]:
                self.cancel_listening()
        elif any(pressed):
            self.waiting.clear()

    def handle(self, pygame, sdl_controller, event):
        if event.type == pygame.JOYDEVICEADDED:
            joy = pygame.joystick.Joystick(event.device_index)
            by_index, axes = {}, {}
            if sdl_controller is not None:
                try:
                    if sdl_controller.is_controller(event.device_index):
                        mapping = sdl_controller.Controller(event.device_index).get_mapping()
                        by_index = core.parse_mapping(mapping)
                        axes = core.parse_axes(mapping)
                except Exception:
                    by_index, axes = {}, {}
            m = self.mirror
            # (one claim per start: after Open with WoW turns it off and on again, the new one is ours too)
            if m is not None and m.on() and time.time() - m.started_at < 4 and "xbox 360" in joy.get_name().lower() \
                    and self.claimed_at != m.started_at:
                self.claimed_at = m.started_at
                self.virtual_ids.add(joy.get_instance_id())  # (our own virtual pad showing up)
                core.note("controller: our virtual pad showed up (id %d)" % joy.get_instance_id())
                return
            core.note("controller found: %s (id %d)" % (joy.get_name(), joy.get_instance_id()))
            self.devices[joy.get_instance_id()] = {"guid": joy.get_guid(), "name": joy.get_name(),
                                                   "by_index": by_index, "joy": joy, "axes": axes,
                                                   "buttons": joy.get_numbuttons(), "lt": False, "rt": False}
            self.out.put(("devices", self.device_list()))
        elif event.type == pygame.JOYDEVICEREMOVED:
            dev = self.devices.pop(event.instance_id, None)
            self.virtual_ids.discard(event.instance_id)
            self.back_to_wow.push.gone(event.instance_id)
            core.note("controller gone: id %d%s" % (event.instance_id, (" (%s)" % dev["name"]) if dev else ""))
            if dev:
                with self.lock:
                    # (another one of the same kind may still be in)
                    if not any(d["guid"] == dev["guid"] for d in self.devices.values()):
                        self.mapper.release_device(dev["guid"])
            self.out.put(("devices", self.device_list()))
        elif event.type == pygame.JOYAXISMOTION:
            dev = self.devices.get(event.instance_id)
            if not dev:
                return
            axes = dev.get("axes", {})
            if self.mirror is not None and self.mirror.on():
                for name, idx in axes.items():
                    if idx == event.axis:
                        self.mirror.axis(name, event.value)
            if not (self.asleep or self.learning or self.listening()):
                for name, idx in axes.items():
                    if idx == event.axis:
                        self.back_to_wow.axis(event.instance_id, name, event.value)
            # (a trigger's axis sits at -1 released, +1 pressed)
            for name, flag in (("lefttrigger", "lt"), ("righttrigger", "rt")):
                if event.axis == axes.get(name):
                    dev[flag] = event.value > 0
        elif event.type == pygame.JOYHATMOTION:
            dev = self.devices.get(event.instance_id)
            if not dev or event.hat != 0:
                return
            new = core.hat_code(*event.value)
            if self.mirror is not None and self.mirror.on():
                self.mirror.hat(new)
            old = dev.get("hat", 0)
            if old and old != new:
                self.press(dev, core.hat_button(old), False)
            if new and new != old:
                self.press(dev, core.hat_button(new), True)
            dev["hat"] = new
        elif event.type in (pygame.JOYBUTTONDOWN, pygame.JOYBUTTONUP):
            dev = self.devices.get(event.instance_id)
            if not dev:
                return
            if self.mirror is not None and self.mirror.on():
                name = dev["by_index"].get(event.button)
                if name:
                    self.mirror.button(name, event.type == pygame.JOYBUTTONDOWN)
            self.press(dev, event.button, event.type == pygame.JOYBUTTONDOWN)

    def press(self, dev, button, down):
        """One button (or D-pad direction) going down or up."""
        if True:
            mods = core.mods_code(dev.get("lt"), dev.get("rt"))
            if down and self.learning:
                target, self.learning = self.learning, False
                kind, label = core.classify(button, dev["by_index"])
                self.out.put(("learned", dev["guid"], dev["name"], button, kind, label, target, mods))
                return
            if self.asleep:
                return
            config = self.mapper.config
            gb = config.get("gyro_button")
            if gb and gb.get("button") == button and (gb.get("guid") == dev["guid"] or gb.get("device") == dev["name"]):
                self.gyro_held = down
                if down:
                    self.gyro_toggled = not self.gyro_toggled
            # (a talk button held: its release ends the talk whatever the triggers do meanwhile)
            talk = None
            if self.voice is not None:
                if down:
                    talk = core.is_talk(config, dev["guid"], button, mods)
                    if talk:
                        self.talking = (dev["guid"], button, talk)
                elif self.talking and self.talking[0] == dev["guid"] and self.talking[1] == button:
                    talk = self.talking[2]
                    self.talking = None
            if talk:
                self.talk(config, down, talk.get("channel", "default"))
                return
            pad = dev["by_index"].get(button) if down else None
            if pad == "a":
                self.waiting.clear()  # (sent by hand)
            elif pad == "b" and not (dev.get("lt") or dev.get("rt")):
                if not self.cancel_listening():
                    self.throw_away(by_b=True)
            elif not down and self.b_letters and dev["by_index"].get(button) == "b":
                letters, self.b_letters = self.b_letters, 0
                self.chat_work(lambda: (time.sleep(0.1), self.delete_line(letters)))
            # (3.11) a back button acting as LT / RT / LT + LB ... on the virtual controller
            if self.mirror is not None and self.mirror.on():
                import cf_binds
                e = cf_binds.match_entry(config.get("buttons", []), dev["guid"], dev["name"], button)
                if e and e.get("acts"):
                    self.mirror.hold((dev["guid"], button), e["acts"], down)
                    self.out.put(("held", dev["guid"], dev["name"], button, down))
                    return
            with self.lock:
                key = self.mapper.button(dev["guid"], button, down, time.monotonic(), dev["name"])
            self.out.put(("held", dev["guid"], dev["name"], button, down))
            if down and not self.listening() and self.plain(dev, button):
                self.back_to_wow.wanted()
            if down:
                kind, label = core.classify(button, dev["by_index"])
                self.out.put(("press", dev["name"], label, key))

    def listening(self):
        return bool(getattr(self.voice, "held", False))

    def plain(self, dev, button):
        """A button this app has no job for (not a talk button, whatever trigger it goes with, a back button,
        a chord or the gyro button), and not Guide, which opens Steam or the Game Bar."""
        import cf_binds
        c = self.mapper.config
        gb = c.get("gyro_button") or {}
        ours = cf_binds.match_entry(c.get("buttons", []), dev["guid"], dev["name"], button) or any(
            button in ch.get("buttons", []) and (ch.get("guid") == dev["guid"] or ch.get("device") == dev["name"])
            for ch in c.get("chords") or [])
        ours = ours or any(t["guid"] == dev["guid"] and t["button"] == button for t in c.get("talks", []))
        return not (ours or gb.get("button") == button or dev["by_index"].get(button) == "guide")

    def throw_away(self, by_b=False):
        """(3.13, weakdayz: B left the line in chat, and the next one was added to it) B with a line in
        chat, waiting or about to be sent: the line goes and chat closes. True = there was one."""
        pending, self.pending_send = self.pending_send, None
        line = self.pending_line if pending is not None else self.waiting.line if self.waiting.waiting() else None
        if pending is not None:
            pending.cancel()
        self.waiting.clear()
        if line is None:
            return False
        if by_b:
            # (WoW leaves chat on B by itself, at any moment until B is up, and keeps the words there:
            # our Escape came after that and opened the game menu)
            self.b_letters = core.erase_count(line)
        else:
            self.chat_ready()
            self.delete_line(core.erase_count(line))
        self.out.put(("overlay", "(cancelled)"))
        return True

    def cancel_listening(self, close=False):
        """(3.20) Listening since one press: stopped, and nothing is typed. B and Escape close chat in WoW by
        themselves; close=True does it here. True = it was listening."""
        if self.latch.off() is None:
            return False
        self.voice.cancel()
        core.note("talk button: listening cancelled")
        if close and self.mapper.config.get("talk_open_chat", True) and not self.late and wow_in_front():
            self.chat_work(self.close_chat)
        self.out.put(("overlay", "(cancelled)"))
        return True

    def forgotten(self):
        core.note("talk button: no second press in %d s" % self.latch.LIMIT)
        self.cancel_listening(close=True)

    def delete_line(self, letters):
        if wow_in_front():  # (never Backspaces in another window)
            self.close_chat(letters)

    def chat_work(self, what):
        """Something for chat that takes a moment, on its own thread and in order."""
        before = self.opening

        def run():
            if before is not None:
                before.join(2)
            what()

        self.opening = threading.Thread(target=run, daemon=True)
        self.opening.start()

    def open_chat(self):
        """(3.15, lunarwhaler: the game menu came up instead of chat) Chat is open after this, whether it was
        before or not. The app can't see it, and Enter closes a chat that was still open. WoW's "/" key opens
        it or only types a /, and a Backspace takes that away again. False = no such key here."""
        if not (wow_in_front() and slash_works(self.mapper.config)):
            return False
        self.send("SLASH", None)
        time.sleep(0.1)  # (WoW puts the / in a frame or two later)
        self.send("ERASE", 1)
        return True

    def start_chat(self):
        """(the button went down) No "/" key here: chat opens once there are words."""
        self.late = not self.open_chat()

    def close_chat(self, letters=0):
        """(3.15) Chat is closed after this, and never the game menu: opened first if it wasn't. `letters`:
        that many are deleted, since Escape only empties the box in one of WoW's chat styles."""
        sure = self.open_chat()
        if letters:
            self.send("ERASE", letters)
        if sure or letters:
            time.sleep(0.05)
        self.send("ESCAPE", None)

    def chat_ready(self):
        t, self.opening = self.opening, None
        if t is not None:
            t.join(2)

    def open_window(self, config, what, name, chat_open):
        """(3.14) "Bags": chat closes and WoW's own key for them is pressed. None, or why not."""
        import cf_voice
        if not wow_in_front():  # (never a loose key in another program)
            self.out.put(("overlay", "(%s: WoW isn't in front)" % name))
            return "WoW isn't in front"
        import cf_commands
        line = cf_commands.addon_line(what, wow_accounts(config))
        if line:  # (Controller Forever's own window: its command, sent at once)
            core.note("voice command %s: %s" % (name, line))
            if chat_open:
                self.chat_for_words()
            self.type_line(config, line, True)
            self.after_sending(config)
            cf_voice.beep("done", config.get("talk_volume", "normal"))
            self.out.put(("overlay", "(%s)" % name))
            return
        if chat_open and not self.late:
            self.close_chat()
            time.sleep(0.3)
        key = window_key(config, what)
        core.note("voice command %s: key %s" % (name, "-".join(key[0] + [key[1]]) if key else "none"))
        if key is None:
            self.out.put(("overlay", "(%s has no key in WoW. Set one in WoW's Options > Keybindings)" % name))
            return "%s has no key in WoW. Set one in WoW's Options > Keybindings" % name
        self.send("PRESS", key)
        cf_voice.beep("done", config.get("talk_volume", "normal"))
        self.out.put(("overlay", "(%s)" % name))

    def chat_for_words(self):
        """Words go in now. (3.15) No "/" key: chat opens here. (3.16, rook4958: the words never got to chat)
        With one, chat is opened again in case something closed it while they were talking."""
        if self.late:
            self.late = False
            self.send("ENTER", None)
            time.sleep(0.15)
        else:
            self.open_chat()

    def type_line(self, config, line, enter):
        """Pasted, or (3.16) typed with real keys for a PC that is streamed."""
        self.send("TYPE_LETTERS" if config.get("talk_letters") else "TYPE", (line, enter, False))

    def after_sending(self, config):
        """Close chat after sending: safe with every chat style. (3.21) On to start, so without a "/" key (Escape
        alone may open the game menu) or outside WoW only for who switched it on."""
        if config.get("talk_close", False) and (config.get("talk_close_own") or (wow_in_front() and slash_works(config))):
            time.sleep(0.12)
            self.close_chat()

    def talk(self, config, down, channel="default"):
        """Hold: chat opens (Enter) and the mic listens. Let go: the words
        go in (with the button's channel, or the one said first), and are
        sent if chosen; nothing heard, or "cancel", closes chat.
        (3.20) "Press once to start, again to stop": the second press is the letting go."""
        import cf_voice
        open_chat = config.get("talk_open_chat", True)
        latched = None
        if down:
            latched = self.latch.off()
            self.skip_up = latched is not None
        elif self.skip_up:
            self.skip_up = False
            return
        elif self.latch.channel is not None:
            return  # (it goes on listening)
        if latched is not None:
            channel = latched
        elif down:
            # (a tap while a line waits to be sent: the line is thrown away)
            if self.pending_send is not None:
                self.throw_away()
                self.cancel_until = time.time() + 1.0
                return
            if config.get("talk_wow_only") and not wow_in_front():
                # (3.10, mottigejean: it typed into Discord) only WoW gets the words
                core.note("talk button down: WoW isn't in front (%s) - nothing done" % front_title())
                self.out.put(("overlay", "(Not typed: WoW isn't in front. To allow other windows, turn off Only type into WoW)"))
                self.blocked_press = True
                return
            self.blocked_press = False
            if self.waiting.waiting():
                # (the line left in chat: a tap sends it, a hold deletes it - no microphone)
                self.tap_or_hold.down(self.throw_away)
                self.blocked_press = True
                return
            started = self.voice.start(config.get("talk_mic"))
            core.note("talk button down (channel %s): microphone %s, open chat %s"
                      % (channel, "on" if started else "DID NOT START", open_chat))
            if started:
                self.late = False
                if open_chat and not wow_in_front():
                    self.send("ENTER", None)
                elif open_chat:
                    self.chat_work(self.start_chat)  # (on its own: it waits for WoW, and the controller shouldn't)
                cf_voice.beep("start", config.get("talk_volume", "normal"))
                says = "Listening... (%s)" % core.CHANNEL_LABEL.get(channel, channel)
                if config.get("talk_toggle"):
                    self.latch.on(channel, self.forgotten)
                    self.out.put(("talk", says + "   press again when you're done", self.latch.LIMIT + 1))
                else:
                    self.out.put(("talk", says))
            return

        if latched is None and time.time() < getattr(self, "cancel_until", 0):
            return  # (the release of the cancelling tap)
        if latched is None and self.tap_or_hold.up() and self.waiting.take():
            core.note("talk button tapped: sending the line waiting in chat")
            self.send("ENTER", None)
            self.after_sending(config)
            cf_voice.beep("done", config.get("talk_volume", "normal"))
            self.out.put(("overlay", "(sent)"))
        if getattr(self, "blocked_press", False):
            self.blocked_press = False
            return

        def type_text(text):
            import cf_text
            self.chat_ready()
            how, digits, swaps, out_lang, marks = core.write_settings(config)
            # (3.14: "invite" -> /invite, "bags" -> WoW's own key for them)
            command = core.spoken_command(config, text) if text else None
            if command and command[0] == "window":
                self.open_window(config, command[1], command[2], open_chat)
                return
            if command:
                line = command[1]
            else:
                line = core.route_text(text, channel, out_lang) if text else None
                line = cf_text.write_line(line, how, digits, swaps, out_lang, marks) if line else None
            if line and config.get("talk_wow_only") and not wow_in_front():
                core.note("heard %r but WoW isn't in front any more (%s): not typed" % (text, front_title()))
                self.out.put(("overlay", "(Not typed: WoW isn't in front. To allow other windows, turn off Only type into WoW)"))
                return
            core.note("heard %r -> typing %r (send it: %s)" % (text, line, config.get("talk_send", False)))
            if line:
                # (3.15, weakdayz: commands can go right away while lines wait)
                now = bool(command and config.get("talk_send_commands", False))
                send_it = now or config.get("talk_send", False)
                if open_chat:
                    self.chat_for_words()
                if walled():
                    core.note("WoW runs as administrator and this app doesn't: Windows keeps the words out")
                    self.type_line(config, line, send_it)
                    self.out.put(("overlay", WALLED))
                    return
                grace = config.get("talk_grace", 2) if send_it and not now else 0
                if grace and grace > 0:
                    # the words go in now; Enter after the grace, unless a tap cancels
                    self.type_line(config, line, False)
                    self.out.put(("overlay", "%s   (sending in %g s - tap or B to cancel)" % (line, grace)))

                    def go():
                        self.pending_send = None
                        self.send("ENTER", None)
                        self.after_sending(config)
                        cf_voice.beep("done", config.get("talk_volume", "normal"))
                        self.out.put(("overlay", line))

                    timer = threading.Timer(grace, go)
                    timer.daemon = True
                    self.pending_line = line
                    self.pending_send = timer
                    timer.start()
                    return
                self.type_line(config, line, send_it)
                if send_it:
                    self.after_sending(config)
                waits = open_chat and not send_it
                if waits:
                    self.waiting.put(line)
                cf_voice.beep("done", config.get("talk_volume", "normal"))
                self.out.put(("overlay", line + "   (tap to send, hold to delete)" if waits else line))
            else:
                if open_chat and not self.late:
                    self.close_chat()
                self.out.put(("overlay", "(nothing)" if not text else "(cancelled)"))

        self.voice.meant = lambda text: core.meant(config, text)
        self.voice.stop(type_text)

    def phone_line(self, config, line):
        """(3.17) A whole line from the phone: chat opens, the line goes in and is sent. None, or why not."""
        import cf_voice
        if not wow_in_front():
            return "WoW isn't in front on your PC"
        if walled():
            return "WoW runs as administrator, so Windows keeps my words out. Start CF Voice as administrator too"
        self.chat_ready()
        if self.throw_away():  # (a line from a talk button still sat in chat)
            time.sleep(0.1)
        if not self.open_chat():
            self.send("ENTER", None)
            time.sleep(0.15)
        core.note("phone: typing %r" % (line,))
        self.type_line(config, line, True)
        if slash_works(self.mapper.config):  # (3.18: chat stayed open in WoW's "IM" style, and the phone's
            time.sleep(0.12)                  # Bags and Map keys were typed into it)
            self.close_chat()
        else:
            self.after_sending(config)
        cf_voice.beep("done", config.get("talk_volume", "normal"))
        self.out.put(("overlay", line))
        return None

    def device_list(self):
        return [(d["name"], d["guid"], d["buttons"]) for d in self.devices.values()]

    def set_config(self, config):
        with self.lock:
            self.mapper.release_all()
            self.mapper.config = config


# (raketjan in #cf-voice: a "trollerizer") the fun set Word swaps can add
TROLL_SWAPS = ["the = da", "them = dem", "they = dey", "this = dis", "that = dat", "you = ya", "your = ur",
               "are = r", "going to = gonna", "want to = wanna", "my = me", "yes = yarr", "hello = oi"]


WALLED = ("(WoW runs as administrator, so Windows keeps my words out. Close CF Voice, right-click it "
          "and pick Run as administrator)")


def _front_process():
    """(exe with its folder, window title) of the window in front (Windows only)."""
    try:
        import ctypes
        from ctypes import wintypes
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        hwnd = user32.GetForegroundWindow()
        title = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(ctypes.c_void_p(hwnd), title, 256)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
        kernel32.OpenProcess.restype = ctypes.c_void_p
        h = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        exe = ""
        if h:
            buf = ctypes.create_unicode_buffer(520)
            size = wintypes.DWORD(520)
            if kernel32.QueryFullProcessImageNameW(ctypes.c_void_p(h), 0, buf, ctypes.byref(size)):
                exe = buf.value
            kernel32.CloseHandle(ctypes.c_void_p(h))
        return exe, title.value
    except Exception:
        return "", ""


def wow_in_front():
    """WoW (Wow.exe, WowClassic.exe ...) is the window in front."""
    exe, title = _front_process()
    ours = core.is_wow_window(os.path.basename(exe), title)
    if ours and exe:
        _RUNNING["wow"] = os.path.dirname(exe)
    return ours


def walled():
    """(3.16) WoW is in front and runs as administrator while this app doesn't: Windows drops our keys and
    says nothing about it."""
    try:
        import ctypes
        from ctypes import wintypes
        if not wow_in_front() or ctypes.windll.shell32.IsUserAnAdmin():
            return False
        user32, kernel32, advapi32 = (ctypes.WinDLL(n, use_last_error=True) for n in ("user32", "kernel32", "advapi32"))
        user32.GetForegroundWindow.restype = kernel32.OpenProcess.restype = ctypes.c_void_p
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(user32.GetForegroundWindow()), ctypes.byref(pid))
        return elevated(kernel32, advapi32, pid.value)
    except Exception:
        return False


def elevated(kernel32, advapi32, pid):
    """That program runs as administrator (or Windows won't say: it doesn't let us near those)."""
    import ctypes
    from ctypes import wintypes
    denied = 5
    h = kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return ctypes.get_last_error() == denied
    token = ctypes.c_void_p()
    try:
        if not advapi32.OpenProcessToken(ctypes.c_void_p(h), 8, ctypes.byref(token)):
            return ctypes.get_last_error() == denied
        on, size = wintypes.DWORD(), wintypes.DWORD()
        advapi32.GetTokenInformation(token, 20, ctypes.byref(on), 4, ctypes.byref(size))  # (20: TokenElevation)
        return bool(on.value)
    finally:
        if token.value:
            kernel32.CloseHandle(token)
        kernel32.CloseHandle(ctypes.c_void_p(h))


_ACCOUNTS, _RUNNING = {}, {}


def wow_accounts(config):
    """(3.14) WoW Forever's WTF/Account folder: the one of the WoW that runs. (3.16) Looking all over the PC
    can take seconds (a network drive that is off) and came back at every press when nothing was found."""
    import cf_sync
    if _RUNNING.get("wow"):
        return cf_sync.accounts_dir(_RUNNING["wow"])
    wow = config.get("sync_wow") or ""
    if wow not in _ACCOUNTS:
        _ACCOUNTS[wow] = cf_sync.accounts_dir(wow or cf_sync.find_wow())
    return _ACCOUNTS[wow]


def window_key(config, what):
    """(3.14) The key WoW has for a window, from its own settings (read again each time: it's a small file)."""
    import cf_commands
    return cf_commands.key_for(what, cf_commands.saved_keys(wow_accounts(config)))


def slash_works(config):
    """(3.15) WoW's "/" key can be pressed: this keyboard has a plain one and WoW still uses it for chat."""
    import ctypes
    import cf_commands
    return (core.slash_code(ctypes.WinDLL("user32")) is not None
            and cf_commands.slash_key(cf_commands.saved_keys(wow_accounts(config))))


def front_title():
    exe, title = _front_process()
    return "%s - %s" % (os.path.basename(exe) or "?", title or "?")


class PhoneHost:
    """(3.17) What cf_phone.Link needs from the Windows app. Called from the phone's threads."""

    def __init__(self, pads):
        self.pads = pads

    def config(self):
        return self.pads.mapper.config

    def state(self):
        import cf_commands
        import cf_wowwatch
        config, voice = self.config(), self.pads.voice
        wow = "front" if wow_in_front() else "running" if cf_wowwatch.wow_running() else "off"
        ready = voice is not None and voice.model is not None and not voice.loading
        return {"wow": wow, "engine": "ready" if ready else "loading", "language": core.typed_language(config) or "en",
                "own": cf_commands.parse_custom(config.get("talk_own_commands") or [])}

    def line(self, text):
        return self.pads.phone_line(self.config(), text)

    def window(self, what, name):
        import cf_commands
        line = cf_commands.addon_line(what, wow_accounts(self.config())) if wow_in_front() else None
        if line:  # (Controller Forever's own window)
            return self.line(line)
        why = self.pads.open_window(self.config(), what, name, False)
        return "WoW isn't in front on your PC" if why == "WoW isn't in front" else why

    def talk_start(self):
        voice = self.pads.voice
        if voice is None or voice.model is None:
            return "The speech engine is still loading on your PC"
        if not voice.start(remote=True):
            return "CF Voice is listening to your PC's microphone right now"
        core.note("phone: listening")
        self.pads.out.put(("talk", "Listening to your phone..."))
        return None

    def talk_audio(self, sound):
        self.pads.voice.feed(sound)

    def talk_stop(self, done):
        config = self.config()

        def heard(text):
            self.pads.out.put(("overlay", "(phone: %s)" % text if text else "(nothing)"))
            done(text)

        self.pads.voice.meant = lambda text: core.meant(config, text)
        self.pads.voice.stop(heard)

    def talk_cancel(self):
        self.pads.voice.drop()
        self.pads.out.put(("overlay", "(cancelled)"))

    def changed(self):
        self.pads.out.put(("phone",))


def list_controllers():
    """--list: what SDL sees, and nothing sent."""
    import pygame
    pygame.display.init()
    pygame.joystick.init()
    try:
        from pygame._sdl2 import controller as sdl_controller
        sdl_controller.init()
    except Exception:
        sdl_controller = None
    pygame.event.pump()
    count = pygame.joystick.get_count()
    print("%d controller(s)" % count)
    for i in range(count):
        joy = pygame.joystick.Joystick(i)
        by = {}
        if sdl_controller is not None and sdl_controller.is_controller(i):
            by = core.parse_mapping(sdl_controller.Controller(i).get_mapping())
        extra = [b for b in range(joy.get_numbuttons()) if core.classify(b, by)[0] == "extra"]
        print("- %s  guid=%s  buttons=%d  own buttons (back button candidates): %s"
              % (joy.get_name(), joy.get_guid(), joy.get_numbuttons(),
                 ", ".join(core.classify(b, by)[1] for b in extra) or "none"))
    pygame.quit()


def apply_theme(root, ttk):
    """12-15: Controller Forever's look - dark panels, gold headings, blue accents."""
    C = {"bg": "#0f1218", "pan": "#171c25", "pan2": "#1f2633", "line": "#2a3343", "ink": "#e9edf3",
         "mut": "#9aa6b8", "dim": "#6f7b8e", "gold": "#d9b25a", "blue": "#4aa8ff", "blue2": "#6cbaff",
         "grn": "#5fd38d", "grn2": "#7be0a3", "red": "#ff6b5b", "red2": "#ff8a7d"}
    root.configure(bg=C["bg"])
    for opt, val in (("*Background", C["bg"]), ("*Foreground", C["ink"]), ("*Font", ("Segoe UI", 10)),
                     ("*TCombobox*Listbox.background", C["pan2"]), ("*TCombobox*Listbox.foreground", C["ink"]),
                     ("*TCombobox*Listbox.selectBackground", C["blue"]),
                     ("*TCombobox*Listbox.selectForeground", "#06121f")):
        root.option_add(opt, val)
    try:  # dark Windows title bar (Windows 10 20H1+ / 11)
        import ctypes
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        on = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), ctypes.sizeof(on))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(ctypes.c_int(0x00181210)), 4)
    except Exception:
        pass
    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure(".", background=C["bg"], foreground=C["ink"], fieldbackground=C["pan2"], bordercolor=C["line"],
                 lightcolor=C["pan"], darkcolor=C["pan"], troughcolor=C["pan2"], focuscolor=C["blue"],
                 font=("Segoe UI", 10))
    st.configure("TButton", background=C["pan2"], foreground=C["ink"], padding=(12, 5), relief="flat")
    st.map("TButton", background=[("active", C["line"]), ("pressed", C["line"])])
    st.configure("Ghost.TButton", background=C["pan2"], foreground=C["ink"], padding=(10, 4), bordercolor=C["pan2"],
                 lightcolor=C["pan2"], darkcolor=C["pan2"])
    st.map("Ghost.TButton", background=[("active", C["line"])], lightcolor=[("active", C["line"])], darkcolor=[("active", C["line"])])
    st.configure("Accent.TButton", background=C["blue"], foreground="#06121f", font=("Segoe UI Semibold", 10))
    st.map("Accent.TButton", background=[("active", C["blue2"]), ("pressed", C["blue2"])])
    st.configure("TCheckbutton", background=C["bg"], foreground=C["ink"], indicatorbackground=C["pan2"],
                 indicatorforeground=C["blue"], padding=(0, 3))
    st.map("TCheckbutton", background=[("active", C["bg"])], indicatorbackground=[("selected", C["blue"])],
           indicatorforeground=[("selected", "#06121f")])
    st.configure("TCombobox", fieldbackground=C["pan2"], background=C["pan2"], foreground=C["ink"],
                 arrowcolor=C["mut"], padding=(8, 4), selectbackground=C["pan2"], selectforeground=C["ink"],
                 bordercolor=C["pan2"], lightcolor=C["pan2"], darkcolor=C["pan2"], arrowsize=13)
    st.map("TCombobox", fieldbackground=[("readonly", C["pan2"])], foreground=[("readonly", C["ink"])],
           background=[("active", C["line"]), ("readonly", C["pan2"])], arrowcolor=[("active", C["ink"])],
           bordercolor=[("focus", C["blue"])], lightcolor=[("focus", C["pan2"])], darkcolor=[("focus", C["pan2"])],
           selectbackground=[("readonly", C["pan2"])], selectforeground=[("readonly", C["ink"])])
    st.configure("Treeview", background=C["pan"], fieldbackground=C["pan"], foreground=C["ink"], rowheight=24,
                 borderwidth=0)
    st.map("Treeview", background=[("selected", C["blue"])], foreground=[("selected", "#06121f")])
    st.configure("Treeview.Heading", background=C["pan2"], foreground=C["mut"], relief="flat",
                 font=("Segoe UI Semibold", 9), padding=(6, 5))
    st.map("Treeview.Heading", background=[("active", C["pan2"])])
    return C


def card(root, C, title, sub):
    """A CF panel: gold title, grey line under it; returns the frame to fill."""
    outer = tk_frame(root, C["line"])
    outer.pack(fill="x", padx=16, pady=6)
    inner = tk_frame(outer, C["pan"])
    inner.pack(fill="both", expand=True, padx=1, pady=1)
    import tkinter as tk
    tk.Label(inner, text=title, fg=C["gold"], bg=C["pan"], font=("Segoe UI Semibold", 11)).pack(anchor="w", padx=10, pady=(10, 0))
    tk.Label(inner, text=sub, fg=C["mut"], bg=C["pan"]).pack(anchor="w", padx=10, pady=(0, 4))
    return inner


def tk_frame(parent, bg):
    import tkinter as tk
    return tk.Frame(parent, bg=bg)


def main_window():
    import tkinter as tk
    from tkinter import messagebox, ttk

    # (10-20: the talk log starts with what we are and how we run)
    try:
        import ctypes
        admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        admin = "?"
    core.note("---- %s %s started (as administrator: %s)" % (APP_NAME, VERSION, admin))
    config = core.load_config()
    send = core.windows_sender() if sys.platform == "win32" else (lambda key, down: None)
    pads = Pads(config, send)
    pads.start()

    root = tk.Tk()
    root.title("%s %s" % (APP_NAME, VERSION))
    pad = {"padx": 10, "pady": 4}
    C = apply_theme(root, ttk)
    import cf_strip
    import cf_ui
    art = cf_ui.Art(root, C)
    cf_ui.style_buttons(ttk.Style(root), art, C)
    S = art.s if art.ok else cf_ui.ui_scale(root)
    root.minsize(int(700 * S), int(460 * S))
    # (3.11 revamp, owner: "the scroll wheel" - a closed drop-down changed its value under the wheel)
    root.unbind_class("TCombobox", "<MouseWheel>")
    globals_box = {}
    st_ = ttk.Style(root)
    # (a slim bar, no arrows: clam's arrowsize is the bar's thickness)
    st_.layout("CF.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
        ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nsew"})]})])
    st_.configure("CF.Vertical.TScrollbar", background="#3a4558", troughcolor=C["bg"], bordercolor=C["bg"],
                  lightcolor="#3a4558", darkcolor="#3a4558", gripcount=0, arrowsize=int(7 * S))
    st_.map("CF.Vertical.TScrollbar", background=[("active", C["dim"])], lightcolor=[("active", C["dim"])],
            darkcolor=[("active", C["dim"])])
    status_var = tk.StringVar(value="")
    on_var = tk.StringVar()
    learn_box = {"win": None, "deadline": 0}
    devices_var = tk.StringVar(value="Looking for controllers...")
    press_var = tk.StringVar(value="")
    engine_var = tk.StringVar(value="Speech engine: not loaded")
    heard_var = tk.StringVar(value="")

    def label(parent, text=None, var=None, fg=None, font=None, **kw):
        return tk.Label(parent, text=text, textvariable=var, fg=fg or C["ink"], bg=parent["bg"],
                        font=font or ("Segoe UI", 10), justify="left", **kw)

    # ---- 3.11 revamp (owner: "very word busy and very ugly, scrolling doesn't feel good"):
    # a sidebar of short pages instead of one long one; hints on hover; messages in one line at the bottom.
    side = tk.Frame(root, bg=C["pan"], width=int(190 * S))
    side.pack(side="left", fill="y")
    side.pack_propagate(False)
    tk.Frame(root, bg=C["line"], width=1).pack(side="left", fill="y")
    main = tk.Frame(root, bg=C["bg"])
    main.pack(side="left", fill="both", expand=True)

    brand = tk.Frame(side, bg=C["pan"])
    brand.pack(fill="x", padx=18, pady=(20, 18))
    label(brand, "CONTROLLER FOREVER", fg=C["gold"], font=("Segoe UI Semibold", 8)).pack(anchor="w")
    label(brand, "Buttons & Voice", font=("Georgia", 13, "bold")).pack(anchor="w")
    label(brand, "Version %s" % VERSION, fg=C["dim"], font=("Segoe UI", 9)).pack(anchor="w")
    battery_var = tk.StringVar(value="")  # (3.11: controller battery)
    label(side, var=battery_var, fg=C["dim"], font=("Segoe UI", 9), wraplength=int(160 * S)).pack(
        side="bottom", anchor="w", padx=18, pady=16)

    # top: the speech engine's state and the last line heard
    top = tk.Frame(main, bg=C["bg"])
    top.pack(fill="x", padx=26, pady=(16, 0))
    dot = tk.Label(top, text="\u25cf", fg=C["mut"], bg=C["bg"], font=("Segoe UI", 10))
    dot.pack(side="left")
    label(top, var=engine_var, fg=C["mut"], font=("Segoe UI", 9)).pack(side="left", padx=(4, 0))
    globals_box["engine_dot"] = dot
    heard_lab = label(main, var=heard_var, fg=C["blue"], font=("Segoe UI Semibold", 10), anchor="w")

    def heard_shown(*_):
        if heard_var.get():
            heard_lab.pack(fill="x", padx=26, pady=(4, 0), after=top)
        else:
            heard_lab.pack_forget()

    heard_var.trace_add("write", heard_shown)

    # bottom: one message line (it clears itself after a while)
    foot = tk.Frame(main, bg=C["pan"])
    tk.Frame(foot, bg=C["line"], height=1).pack(fill="x")
    status_lab = label(foot, var=status_var, fg=C["grn"])
    status_lab.pack(anchor="w", padx=26, pady=9)
    holder = tk.Frame(main, bg=C["bg"])
    holder.pack(fill="both", expand=True, pady=(10, 0))
    stat_t = {"t": 0}

    def status_shown(*_):
        stat_t["t"] = time.time()
        if status_var.get():
            foot.pack(side="bottom", fill="x", before=holder)
        else:
            foot.pack_forget()

    status_var.trace_add("write", status_shown)

    def wraps(e):
        w = max(200, e.width - int(60 * S))
        heard_lab.configure(wraplength=w)
        status_lab.configure(wraplength=w)

    main.bind("<Configure>", wraps, add="+")

    pages, nav, cur = {}, {}, {"k": None}

    def paint_nav(hover=None):
        for k, (it, bar_, ic, tx) in nav.items():
            on = k == cur["k"]
            bg = C["pan2"] if on or k == hover else C["pan"]
            for w in (it, ic, tx):
                w.configure(bg=bg)
            bar_.configure(bg=C["gold"] if on else bg)
            ic.configure(fg=C["gold"] if on else C["mut"])
            tx.configure(fg=C["ink"] if on else C["mut"], font=("Segoe UI Semibold" if on else "Segoe UI", 10))

    def show_page(key):
        if key not in pages or key == cur["k"]:
            return
        for pg in pages.values():
            pg["outer"].pack_forget()
        pages[key]["outer"].pack(fill="both", expand=True)
        cur["k"] = key
        paint_nav()
        if config.get("ui_page") != key:
            config["ui_page"] = key
            core.save_config(config)

    def make_page(key, title, icon):
        """A page: a heading, its own smooth-scrolling area, and a sidebar entry."""
        outer = tk.Frame(holder, bg=C["bg"])
        cv = tk.Canvas(outer, bg=C["bg"], highlightthickness=0, bd=0, yscrollincrement=1)
        sb = ttk.Scrollbar(outer, orient="vertical", command=cv.yview, style="CF.Vertical.TScrollbar")
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(cv, bg=C["bg"])
        item = cv.create_window(0, 0, window=inner, anchor="nw")
        pg = {"outer": outer, "cv": cv, "inner": inner, "fit": None, "goal": 0.0, "moving": False}

        def fits(_=None):
            h = inner.winfo_reqheight()
            cv.configure(scrollregion=(0, 0, inner.winfo_reqwidth(), h))
            ok = h <= cv.winfo_height() + 1
            if ok != pg["fit"]:
                pg["fit"] = ok
                if ok:
                    sb.pack_forget()
                    cv.yview_moveto(0)
                    pg["goal"] = 0.0
                else:
                    sb.pack(side="right", fill="y", padx=(0, 3), pady=3, before=cv)

        inner.bind("<Configure>", fits)
        cv.bind("<Configure>", lambda e: (cv.itemconfigure(item, width=e.width), fits()))
        pages[key] = pg
        it = tk.Frame(side, bg=C["pan"], cursor="hand2")
        it.pack(fill="x", pady=1)
        bar_ = tk.Frame(it, bg=C["pan"], width=3)
        bar_.pack(side="left", fill="y")
        ic = tk.Label(it, text=icon, font=("Segoe MDL2 Assets", 12), bg=C["pan"], width=2, cursor="hand2")
        ic.pack(side="left", padx=(14, 8), pady=10)
        tx = tk.Label(it, text=title, bg=C["pan"], anchor="w", cursor="hand2")
        tx.pack(side="left", fill="x")
        nav[key] = (it, bar_, ic, tx)
        for w in (it, ic, tx):
            w.bind("<Button-1>", lambda e, k=key: show_page(k))
            w.bind("<Enter>", lambda e, k=key: paint_nav(k))
            w.bind("<Leave>", lambda e: paint_nav())
        hd = tk.Frame(inner, bg=C["bg"])
        hd.pack(fill="x", padx=26, pady=(4, 2))
        label(hd, title, font=("Segoe UI Semibold", 17)).pack(side="left")
        pg["head"] = hd
        return inner

    def glide(pg):
        """Ease toward the wheel's goal (about 120 steps a second) instead of jumping."""
        cv = pg["cv"]
        total = max(1, pg["inner"].winfo_reqheight())
        now = cv.canvasy(0)
        d = pg["goal"] - now
        if abs(d) < 1:
            cv.yview_moveto(pg["goal"] / total)
            pg["moving"] = False
            return
        step = d * 0.22
        if abs(step) < 1:
            step = 1 if d > 0 else -1
        cv.yview_moveto((now + step) / total)
        root.after(8, lambda: glide(pg))

    def wheel(e):
        pg = pages.get(cur["k"])
        if not pg or pg["fit"]:
            return
        w = root.winfo_containing(e.x_root, e.y_root)
        while w is not None and w is not pg["cv"]:
            if w is root:
                return
            w = w.master
        if w is None:
            return
        cv = pg["cv"]
        room = max(0, pg["inner"].winfo_reqheight() - cv.winfo_height())
        start = pg["goal"] if pg["moving"] else cv.canvasy(0)
        pg["goal"] = max(0.0, min(room, start - e.delta / 120.0 * 70 * S))
        if not pg["moving"]:
            pg["moving"] = True
            glide(pg)

    root.bind_all("<MouseWheel>", wheel, add="+")

    def group(parent, title=None):
        """A gold heading and a card to hold rows."""
        if title:
            label(parent, title.upper(), fg=C["gold"], font=("Segoe UI Semibold", 9)).pack(
                anchor="w", padx=28, pady=(16, 6))
        edge = tk.Frame(parent, bg=C["line"])
        edge.pack(fill="x", padx=26)
        card_ = tk.Frame(edge, bg=C["pan"])
        card_.pack(fill="x", padx=1, pady=1)
        return card_

    def buttons_row(parent):
        f = tk.Frame(parent, bg=parent["bg"])
        f.pack(fill="x", padx=26, pady=(10, 0))
        return f

    def chip(parent, text, hot=False):
        return tk.Label(parent, text=text, fg=C["bg"] if hot else C["ink"], bg=C["gold"] if hot else C["pan2"],
                        font=("Segoe UI Semibold", 9), padx=8, pady=1)

    def text_sheet(title, hint, lines, on_save, extra=None):
        """(owner: "opens a separate window, I don't like that") a list editor drawn over the window,
        like the language picker; returns nothing, on_save(text) is called on Save."""
        sh = tk.Frame(root, bg=C["bg"])
        sh.place(x=0, y=0, relwidth=1, relheight=1)
        hd = tk.Frame(sh, bg=C["bg"])
        hd.pack(fill="x", padx=26, pady=(18, 4))
        back_ = tk.Label(hd, text="\uE72B", font=("Segoe MDL2 Assets", 12), fg=C["mut"], bg=C["bg"], cursor="hand2")
        back_.pack(side="left", padx=(0, 10))
        label(hd, title, font=("Segoe UI Semibold", 17)).pack(side="left")
        label(sh, hint, fg=C["mut"]).pack(anchor="w", padx=28, pady=(0, 10))
        foot_ = tk.Frame(sh, bg=C["bg"])
        foot_.pack(side="bottom", fill="x", padx=26, pady=(10, 18))
        edge = tk.Frame(sh, bg=C["line"])
        edge.pack(fill="both", expand=True, padx=26)
        box = tk.Text(edge, bg=C["pan"], fg=C["ink"], insertbackground=C["ink"], relief="flat", bd=0, padx=12, pady=10,
                      font=("Segoe UI", 11), wrap="word", undo=True, selectbackground=C["blue"])
        box.pack(fill="both", expand=True, padx=1, pady=1)
        box.insert("1.0", chr(10).join(lines))
        box.focus_set()

        def close_(_=None):
            sh.destroy()

        def save_():
            on_save(box.get("1.0", "end"))
            close_()

        back_.bind("<Button-1>", close_)
        ttk.Button(foot_, text="Save", style="Accent.TButton", command=save_).pack(side="left")
        ttk.Button(foot_, text="Cancel", style="Ghost.TButton", command=close_).pack(side="left", padx=6)
        if extra:
            ttk.Button(foot_, text=extra[0], style="Ghost.TButton", command=lambda: extra[1](box)).pack(side="right")
        sh.bind("<Escape>", close_)
        box.bind("<Escape>", close_)

    # ---- update bar (3.11, owner 12-17): shows only when GitHub has a newer version
    import cf_update
    upd = {"info": None, "busy": False, "msg": None, "shown": False}
    upd_bar = tk.Frame(main, bg=C["pan"], highlightthickness=1, highlightbackground=C["gold"])
    upd_var = tk.StringVar(value="")
    label(upd_bar, var=upd_var, fg=C["ink"], font=("Segoe UI Semibold", 10)).pack(side="left", padx=(10, 6), pady=6)
    upd_btn = ttk.Button(upd_bar, style="Accent.TButton", text="Update", command=lambda: start_update())
    upd_btn.pack(side="right", padx=8, pady=4)

    def show_update():
        info = upd["info"]
        if not info or upd["busy"]:
            return
        upd_var.set("Version %s is out (you have %s)." % (info["latest"], VERSION))
        upd_btn.configure(text="Update to %s" % info["latest"] if cf_update.can_self_update() else "Open download page",
                          state="normal")
        if not upd["shown"]:
            upd_bar.pack(fill="x", padx=26, pady=(10, 0), after=top)
            upd["shown"] = True

    upd_wake = threading.Event()  # (3.15: set by Check now)

    def check_loop():
        time.sleep(5)
        while True:
            asked = upd_wake.is_set()
            upd_wake.clear()
            try:
                upd["info"] = cf_update.check()
                if asked:
                    upd["msg"] = ("found" if upd["info"] else "newest", None)
                if upd["info"]:
                    core.note("update: %s is out" % upd["info"]["latest"])
            except Exception as err:
                core.note("update check failed: %s" % (err,))
                if asked:
                    upd["msg"] = ("nocheck", None)
            upd_wake.wait(3600)  # (weakdayz: every hour, was every 6)

    def start_update():
        info = upd["info"]
        if not info or upd["busy"]:
            return
        if not cf_update.can_self_update():
            import webbrowser
            webbrowser.open(info.get("page") or cf_update.PAGE)
            return
        upd["busy"] = True
        upd_btn.configure(state="disabled", text="Downloading...")
        upd_var.set("Downloading %s..." % info["latest"])

        def work():
            exe = cf_update.own_exe()
            try:
                new = cf_update.download(info, exe, progress=lambda f: upd.__setitem__("msg", ("pct", f)))
                upd["msg"] = ("ready", new)
            except Exception as err:
                core.note("update download failed: %s" % (err,))
                upd["msg"] = ("fail", str(err))
        threading.Thread(target=work, daemon=True).start()

    def update_tick():
        msg, upd["msg"] = upd["msg"], None
        if msg and msg[0] == "pct":
            upd_var.set("Downloading %s... %d%%" % (upd["info"]["latest"], int(msg[1] * 100)))
        elif msg and msg[0] == "found":
            status_var.set("Version %s is out: press Update at the top." % upd["info"]["latest"])
        elif msg and msg[0] in ("newest", "nocheck"):
            status_var.set("You have the newest version (%s)." % VERSION if msg[0] == "newest" else
                           "Couldn't reach GitHub to check. Try again in a moment.")
        elif msg and msg[0] == "fail":
            upd["busy"] = False
            upd_var.set("Update didn't download: %s" % msg[1])
            upd_btn.configure(state="normal", text="Try again")
        elif msg and msg[0] == "ready":
            upd_var.set("Restarting into %s..." % upd["info"]["latest"])
            try:
                cf_update.swap(cf_update.own_exe(), msg[1])
                core.note("update: swapped in %s, restarting" % upd["info"]["latest"])
                root.after(200, closing)
            except Exception as err:
                core.note("update swap failed: %s" % (err,))
                upd["busy"] = False
                upd_var.set("Couldn't swap in the new version: %s" % err)
                upd_btn.configure(state="normal", text="Try again")
        elif not upd["busy"]:
            show_update()
            if cf_update.AUTO and upd["info"]:
                start_update()
        root.after(300, update_tick)

    threading.Thread(target=check_loop, daemon=True).start()
    root.after(300, update_tick)

    # ================= VOICE =================
    import cf_voice
    pv = make_page("voice", "Voice", "\uE720")
    talks_box = group(pv, "Talk buttons")

    def talk_label():
        cf_ui.clear(talks_box)
        talks = config.get("talks", [])
        if not talks:
            label(talks_box, "None yet. Add one, hold it and speak.", fg=C["dim"]).pack(anchor="w", padx=14, pady=10)
        for i, t in enumerate(talks):
            f, right = cf_ui.row(talks_box, C, "")
            chip(f.line, t["label"]).pack(side="left", before=f.title)
            f.title.configure(text="\u2192  " + core.CHANNEL_LABEL.get(t["channel"], t["channel"]), fg=C["blue"])
            f.title.pack_configure(padx=(10, 0))
            label(f.line, t["device"], fg=C["dim"], font=("Segoe UI", 9)).pack(side="left", padx=(10, 0))
            cf_ui.icon_button(right, "\uE711", lambda i=i: remove_talk(i), C, C["red"], "Remove").pack(side="right")
        if learn_box.get("missed"):
            _, right = cf_ui.row(talks_box, C, "Nothing came in", "Your button may not reach the app. Pick a key lets you choose its key from a list")
            ttk.Button(right, text="What to check", style="Accent.TButton", command=talk_help).pack(side="right")

    def talk_missed(on):
        """The "Nothing came in" row under the talk buttons, there only after a miss."""
        if bool(learn_box.get("missed")) != on:
            learn_box["missed"] = on
            talk_label()

    def pick_key():
        pads.learning = False
        pick_channel(core.KEYBOARD, "Keyboard", None, "", "key")

    def talk_help():
        _, inner, done = sync_sheet("Nothing came in?", "The button has to reach the app as a controller button or a key.")
        for title, steps in (
            ("ROG Ally (Armoury Crate)", (
                "A button set up for one game only works while that game is in front, so CF Voice may never see it.",
                "Go to Settings > Control Mode > Configure. Give the back button the same key (F9, if WoW doesn't use it) "
                "in both Gamepad Mode and Desktop Mode. Do the same in your WoW game profile if you have one.",
                "Turn off Set as Secondary Function for that button.",
                "Come back and press + Add Talk Button, or Pick a key and choose the key you gave it.")),
            ("Other paddles", (
                "Give the paddle a key in its own program (iCUE, Steam Input...). F13 to F24 do nothing by themselves.",
                "No program? Try the controller's other mode (XInput / DInput / Switch).",
                "Then press Pick a key and choose the key you gave it."))):
            card_ = group(inner, title)
            for n, t in enumerate(steps, 1):
                f_ = tk.Frame(card_, bg=C["pan"])
                f_.pack(fill="x", padx=14, pady=5)
                label(f_, str(n), fg=C["gold"], font=("Segoe UI Semibold", 10)).pack(side="left", anchor="n", padx=(0, 10))
                label(f_, t, wraplength=int(680 * S)).pack(side="left", anchor="w")
        done()

    def set_talk_button():
        # (10-20: an F key works too - a paddle iCUE sends as a key - so no
        # controller is needed for that)
        talk_missed(False)
        pads.learn_armed = False
        pads.learning = "talk"
        learn_box["deadline"] = time.time() + 10
        status_var.set("Press a controller button (hold LT / RT first for a combo), a key or a mouse side button... (10 s)")

    def remove_talk(i):
        t = config["talks"][i]
        core.remove_talk(config, t["guid"], t["button"], t.get("mods", "none"))
        save()

    def pick_channel(guid, device, button, label_, kind, mods="none"):
        win = tk.Toplevel(root)
        win.title("Talk button")
        win.configure(bg=C["bg"])
        win.transient(root)
        win.grab_set()
        key_box, keys = None, core.keys_to_pick()
        if button is None:  # (3.12.2: the key from a list, for a paddle that only sends it inside the game)
            tk.Label(win, text="Key", font=("Segoe UI Semibold", 10)).grid(row=0, column=0, sticky="w", **pad)
            key_box = ttk.Combobox(win, values=[core.key_name(vk) for vk in keys], state="readonly", width=14, height=16)
            key_box.set(core.key_name(0x7C))  # (F13)
            key_box.grid(row=0, column=1, sticky="w", **pad)
        else:
            tk.Label(win, text="%s%s on %s" % (core.MODS_LABEL[mods], label_, device),
                     font=("Segoe UI Semibold", 10)).grid(row=0, column=0, columnspan=2, sticky="w", **pad)
        tk.Label(win, text="Speaks to").grid(row=1, column=0, sticky="w", **pad)
        box = ttk.Combobox(win, values=[lab for _, lab, _ in core.CHANNELS], state="readonly", width=14)
        box.set(core.CHANNELS[0][1])
        box.grid(row=1, column=1, sticky="w", **pad)
        tk.Label(win, fg=C["dim"], wraplength=340, justify="left", font=("Segoe UI", 9),
                 text=("Pick the key your paddle's program sends (Armoury Crate, iCUE...). F13 - F24 do nothing in WoW by themselves.\n\n"
                       if button is None else "") +
                      "Tip: say the channel first to switch: \"party ready\", \"whisper on my way\". "
                      "Say \"cancel\" to throw a line away.").grid(row=2, column=0, columnspan=2, sticky="w", **pad)

        def ok():
            nonlocal button, label_, device, kind
            if key_box is not None:
                button = keys[key_box.current()]
                label_, device = core.key_name(button), "Mouse" if button in core.MOUSE_KEYS else "Keyboard"
                kind = "key" if core.key_is_spare(button) else "typing" if core.key_is_swallowed(button) else "regular"
            learn_box["missed"] = False
            key = "default"
            for k, lab, _ in core.CHANNELS:
                if lab == box.get():
                    key = k
            core.set_talk(config, guid, device, button, label_, key, mods)
            save()
            win.destroy()
            status_var.set("Talk button: %s%s \u2192 %s.%s" % (core.MODS_LABEL[mods], label_, core.CHANNEL_LABEL[key], (
                " It still does its own job in WoW too." if kind == "regular" else
                " WoW won't get %s while this app is open." % label_ if kind == "typing" else "")))

        ttk.Button(win, text="Save", style="Accent.TButton", command=ok).grid(row=3, column=0, **pad)
        ttk.Button(win, text="Cancel", style="Ghost.TButton", command=win.destroy).grid(row=3, column=1, **pad)

    row_ = buttons_row(pv)
    ttk.Button(row_, style="Accent.TButton", text="+ Add Talk Button", command=set_talk_button).pack(side="left")
    ttk.Button(row_, style="Ghost.TButton", text="Pick a key", command=pick_key).pack(side="left", padx=(10, 0))

    # ---- options
    open_var = tk.BooleanVar(value=config.get("talk_open_chat", True))
    send_var = tk.BooleanVar(value=config.get("talk_send", False))
    close_var = tk.BooleanVar(value=config.get("talk_close", True))
    always_var = tk.BooleanVar(value=config.get("talk_always", False))
    toggle_var = tk.BooleanVar(value=config.get("talk_toggle", False))
    overlay_var = tk.BooleanVar(value=config.get("talk_overlay", True))
    wowonly_var = tk.BooleanVar(value=config.get("talk_wow_only", False))
    letters_var = tk.BooleanVar(value=config.get("talk_letters", False))
    digits_var = tk.BooleanVar(value=config.get("talk_digits", True))
    marks_var = tk.BooleanVar(value=config.get("talk_marks", True))
    commands_var = tk.BooleanVar(value=config.get("talk_commands", True))
    now_var = tk.BooleanVar(value=config.get("talk_send_commands", False))

    def options_changed(*_):
        if bool(close_var.get()) != config.get("talk_close", True):
            config["talk_close_own"] = bool(close_var.get())
        config["talk_open_chat"], config["talk_send"], config["talk_close"] = bool(open_var.get()), bool(send_var.get()), bool(close_var.get())
        config["talk_wow_only"], config["talk_digits"] = bool(wowonly_var.get()), bool(digits_var.get())
        config["talk_marks"], config["talk_letters"] = bool(marks_var.get()), bool(letters_var.get())
        config["talk_commands"], config["talk_send_commands"] = bool(commands_var.get()), bool(now_var.get())
        config["talk_always"], config["talk_overlay"] = bool(always_var.get()), bool(overlay_var.get())
        config["talk_toggle"] = bool(toggle_var.get())
        save()
        voice.set_always(config["talk_always"] and not pads.asleep, config.get("talk_mic"))
        if not config["talk_overlay"]:
            strip.stop_move()
            strip.hide()
        spot_row()

    def toggles(parent, items):
        for text, var, sub in items:
            cf_ui.toggle_row(parent, C, art, text, var, options_changed, sub)

    b = group(pv, "Language and microphone")
    # (12-16) language + engine: one summary row; Change opens the language picker
    lang_row, lang_right = cf_ui.row(b, C, "Language")
    lang_title = lang_row.title
    lang_detail = tk.Label(lang_row.left, text="", fg=C["dim"], bg=b["bg"], font=("Segoe UI", 9), anchor="w")
    lang_detail.pack(anchor="w")

    def show_language(flash=False):
        lang = config.get("talk_language", "en")
        eng = config["talk_model"]
        lang_title.configure(text="%s  \u00b7  %s" % (core.LANGUAGE_NAME.get(lang, lang), core.ENGINE_SHORT.get(eng, core.MODELS.get(eng, eng))))
        m = core.RANKING.get(lang, {}).get(eng)
        lang_detail.configure(text=("%.1f%% errors  \u00b7  %.1f s%s" % (m[0], m[1], "  \u00b7  \u2605 recommended" if eng == core.best_engine(lang) else ""))
                              if m else "Not tested on WoW lines yet")
        target = config.get("talk_translate")
        if target and core.translate_engine(lang, target, eng):
            using = core.engine_to_load(config)
            lang_detail.configure(text="Typed in %s  \u00b7  translated by %s" % (core.LANGUAGE_NAME[target], core.ENGINE_SHORT.get(using, using)))
        if flash:
            seq = [C["blue2"], C["blue"], C["ink"]]
            for i, col in enumerate(seq):
                root.after(140 * i, lambda c=col: lang_title.configure(fg=c))

    def apply_language(lang, eng):
        config["talk_language"], config["talk_model"] = lang, eng
        tr_refresh()
        voice.set_language(lang, config.get("talk_translate"))
        save()
        voice.load(core.engine_to_load(config))
        show_language(flash=True)

    if config["talk_model"] not in core.engines_for(config.get("talk_language", "en")):
        config["talk_model"] = core.best_engine(config.get("talk_language", "en"))
    picker = {"p": None}

    def open_picker():
        import cf_langpick
        if cf_langpick.Image is None:
            return
        picker["p"] = cf_langpick.Picker(root, C, art.s if art.ok else 1.0, config, voice, apply_language,
                                         on_close=lambda: show_language(flash=True))
        picker["p"].open()

    ttk.Button(lang_right, style="Ghost.TButton", text="Change Language", command=open_picker).pack(side="right")
    _, mic_right = cf_ui.row(b, C, "Microphone")
    mics = ["System default"] + [name for _, name in cf_voice.microphones()]
    mic_box = ttk.Combobox(mic_right, values=mics, state="readonly", width=26)
    mic_box.set(config["talk_mic"] if config["talk_mic"] in mics else "System default")

    def mic_changed(*_):
        config["talk_mic"] = None if mic_box.get() == "System default" else mic_box.get()
        save()
        if config.get("talk_always") and not pads.asleep:
            voice.set_always(False)
            voice.set_always(True, config["talk_mic"])

    mic_box.bind("<<ComboboxSelected>>", mic_changed)

    def test_mic():
        if config.get("talk_always"):
            voice.set_always(False)
        cf_voice.mic_test(config.get("talk_mic"), 3, lambda text: pads.out.put(("engine", text)))
        if config.get("talk_always"):
            root.after(3600, lambda: voice.set_always(not pads.asleep, config.get("talk_mic")))

    ttk.Button(mic_right, style="Ghost.TButton", text="Test", command=test_mic).pack(side="right")
    mic_box.pack(side="right", padx=(0, 8))

    b = group(pv, "Listening")
    toggles(b, [("Press once to start, again to stop", toggle_var, "No holding while you speak. B or Escape cancels"),
                ("Always listening", always_var, "Catches the first word. Best with a wired / USB mic.")])
    _, right = cf_ui.row(b, C, "Beep volume", "The sound when it starts listening and when your words are in")

    def volume_changed(*_):
        config["talk_volume"] = [k for k, v in core.VOLUMES if v == volume_box.get()][0]
        save()
        cf_voice.beep("start", config["talk_volume"])  # (so you hear it)

    volume_box = ttk.Combobox(right, values=[v for _, v in core.VOLUMES], state="readonly", width=9)
    volume_box.set(dict(core.VOLUMES)[config.get("talk_volume", "normal")])
    volume_box.bind("<<ComboboxSelected>>", volume_changed)
    volume_box.pack(side="right")
    # (3.13, weakdayz in #cf-voice: open mic on Discord, friends heard every line)
    import cf_hush
    hush_var = tk.BooleanVar(value=config.get("talk_hush", False))

    def hush_help():
        key = config["talk_hush_key"]
        sh_, inner, done = sync_sheet("Mute me in Discord", "You do this once. Discord then mutes you while CF Voice listens.")
        n = 0
        for title, steps in (
            ("Add the keybind", (
                "In the Discord app, open User Settings > System > Custom Keybinds and press + Add a Keybind.",
                "Set Keybind Action to Push to Mute.")),
            ("Give it the key", (
                "Press Send the key at the bottom of this page. You have 5 seconds.",
                "In Discord, press Record Keybind on the Push to Mute row, then don't touch anything.",
                "The box shows %s, the key CF Voice presses for you." % key,
                "Close Discord's settings: keybinds are off while they're open.")),
            ("Check it", (
                "Join a voice channel and hold your talk button. Discord shows you muted until you let go.",
                "Not muted? In Discord's Voice & Video settings, the input mode has to be Voice Activity."))):
            card_ = group(inner, title)
            for t in steps:
                n += 1
                f_ = tk.Frame(card_, bg=C["pan"])
                f_.pack(fill="x", padx=14, pady=5)
                label(f_, str(n), fg=C["gold"], font=("Segoe UI Semibold", 10)).pack(side="left", anchor="n", padx=(0, 10))
                label(f_, t, wraplength=int(680 * S)).pack(side="left", anchor="w")
        row_ = tk.Frame(inner, bg=C["bg"])
        row_.pack(fill="x", padx=26, pady=(14, 0))
        go = ttk.Button(row_, style="Accent.TButton", text="Send the key")
        go.pack(side="left")

        def count(left):
            if not sh_.winfo_exists():
                return
            if left:
                go.configure(text="Sending %s in %d..." % (key, left), state="disabled")
                root.after(1000, count, left - 1)
                return
            pads.send(key, True)
            root.after(200, pads.send, key, False)
            go.configure(text="Sent. Send it again", state="normal")

        go.configure(command=lambda: count(5))
        done()

    def hush_changed(*_):
        on = bool(hush_var.get())
        if on:
            key = cf_hush.pick_key(config)
            if key is None:
                hush_var.set(False)
                status_var.set("No spare key left for Discord: F13 to F24 are all used by your back buttons.")
                return
            fresh = key != config.get("talk_hush_key")
            config["talk_hush_key"] = key
        config["talk_hush"] = on
        save()
        hush_row()
        if on and fresh:
            hush_help()

    cf_ui.toggle_row(b, C, art, "Mute me in Discord while I talk", hush_var, hush_changed,
                     "For open mic: your friends don't hear what you say to CF Voice. Needs a Discord keybind, set up once")
    hush_card = tk.Frame(b, bg=b["bg"])
    hush_card._cf_rows = 1  # (a divider above it)
    hush_line, right = cf_ui.row(hush_card, C, "Discord keybind", "Discord's Push to Mute has to listen to this key")
    ttk.Button(right, style="Ghost.TButton", text="Set up", command=hush_help).pack(side="right")
    hush_after = tk.Frame(b, bg=b["bg"], height=1)
    hush_after.pack(fill="x")

    def hush_row():  # (off = no row for its key)
        if config.get("talk_hush"):
            hush_line.title.configure(text="Discord keybind: %s" % config["talk_hush_key"])
            hush_card.pack(fill="x", before=hush_after)
        else:
            hush_card.pack_forget()

    if config.get("talk_hush"):
        key_ = cf_hush.pick_key(config)
        if key_ != config.get("talk_hush_key"):  # (none saved, or a paddle uses it now: set up again)
            config["talk_hush"] = False
            hush_var.set(False)
    hush_row()
    toggles(b, [("Show the words on screen", overlay_var, "A strip with what it heard, over your game")])
    # (#cf-voice, cuirlayne: the strip sat on their button HUD)
    spot_card = tk.Frame(b, bg=b["bg"])
    spot_card._cf_rows = 1  # (a divider above it)
    _, right = cf_ui.row(spot_card, C, "Words position", "Move it: drag the strip anywhere, also to another screen, then press Done")

    def spot_changed(*_):
        pick = [k for k, v in cf_strip.SPOTS.items() if v == spot_box.get()][0]
        if strip.moving:
            strip.stop_move()
        config["talk_spot"] = pick
        save()
        if pick == "custom" and not config.get("talk_spot_xy"):
            move_strip()
        else:
            strip.show("Your words show here", 2.5)

    def spot_moved():
        spot_box.set(cf_strip.SPOTS[config.get("talk_spot", "bottom")])
        move_btn.configure(text="Move it")
        save()
        strip.show("Your words show here", 2.5)

    def move_strip():
        if strip.moving:
            strip.stop_move()
        else:
            move_btn.configure(text="Done")
            strip.start_move()

    strip = cf_strip.Strip(root, config, spot_moved)
    move_btn = ttk.Button(right, style="Ghost.TButton", text="Move it", command=move_strip)
    move_btn.pack(side="right")
    spot_box = ttk.Combobox(right, values=list(cf_strip.SPOTS.values()), state="readonly", width=9)
    spot_box.set(cf_strip.SPOTS[config.get("talk_spot", "bottom")])
    spot_box.bind("<<ComboboxSelected>>", spot_changed)
    spot_box.pack(side="right", padx=(0, 8))

    def spot_row():  # (no words on screen = no row for where they go)
        if config.get("talk_overlay", True):
            spot_card.pack(fill="x")
        else:
            spot_card.pack_forget()

    spot_row()
    tk.Frame(pv, bg=C["bg"], height=int(18 * S)).pack(fill="x")

    # ================= CHAT =================
    pc = make_page("chat", "Chat", "\uE8BD")
    b = group(pc, "Sending")
    toggles(b, [("Open chat when I press", open_var, None),
                ("Send when I let go", send_var, "Off: the line waits in chat. Tap your talk button to send it, hold it (or press B) to delete it"),
                ("Close chat after sending", close_var, "WoW can leave chat open, and your camera stick does nothing until it closes"),
                ("Only type into WoW", wowonly_var, "Discord, a browser or any other window gets nothing"),
                ("Type the letters instead of pasting", letters_var, "For a PC you stream to this one (Moonlight). A little slower")])
    _, right = cf_ui.row(b, C, "Wait before sending", "Tap your talk button or press B in that time and the line is deleted")
    grace_box = ttk.Combobox(right, values=["0 s", "0.25 s", "0.5 s", "0.75 s", "1 s", "1.5 s", "2 s", "3 s", "5 s"], state="readonly", width=7)
    grace_box.set("%g s" % config.get("talk_grace", 2))
    grace_box.pack(side="right")

    def grace_changed(*_):
        config["talk_grace"] = float(grace_box.get().split()[0])
        save()

    grace_box.bind("<<ComboboxSelected>>", grace_changed)

    # (10-24: WoW words - the engine learns the game's names and slang, and yours)
    wow_var = tk.BooleanVar(value=config.get("wow_words", True))

    def wow_changed(*_):
        config["wow_words"] = bool(wow_var.get())
        save()
        voice.set_words(config["wow_words"], config.get("custom_words", []))
        status_var.set("WoW words: %s." % ("On" if config["wow_words"] else "Off - plain words"))

    def my_words():
        def done(text):
            import wow_vocab
            config["custom_words"] = wow_vocab.clean_custom(text)
            save()
            voice.set_words(config.get("wow_words", True), config["custom_words"])
            status_var.set("My words: %d saved%s." % (len(config["custom_words"]), "" if config.get("wow_words", True)
                                                       else " (turn WoW words on to use them)"))
        text_sheet("My words", "One per line: your characters, guild, friends... spelt your way (e.g. Diail).",
                   config.get("custom_words", []), done)

    b = group(pc, "Words")
    cf_ui.toggle_row(b, C, art, "WoW words", wow_var, wow_changed, "Zones, spells, LFG, OOM... spelt the game's way")
    _, right = cf_ui.row(b, C, "My words", "Your characters, guild and friends, spelt your way")
    ttk.Button(right, style="Ghost.TButton", text="Edit", command=my_words).pack(side="right")

    # (3.10, #cf-voice feedback 12-17) how the words are written
    import cf_text
    b = group(pc, "Writing")
    _, right = cf_ui.row(b, C, "Text style", "Casual: all lowercase, no full stops")
    style_box = ttk.Combobox(right, values=[n for _, n, _ in cf_text.STYLES], state="readonly", width=14)
    style_box.set(cf_text.STYLE_NAME.get(config.get("talk_style", "normal"), "Normal"))
    style_box.pack(side="right")

    def style_changed(*_):
        for k, n, sub in cf_text.STYLES:
            if n == style_box.get():
                config["talk_style"] = k
                status_var.set("Text style: %s - %s." % (n, sub))
        save()

    style_box.bind("<<ComboboxSelected>>", style_changed)
    toggles(b, [("Numbers as digits", digits_var, "\"pull in ten\" is typed \"pull in 10\""),
                ("Spoken punctuation", marks_var, "Say \"question mark\", \"exclamation mark\" or \"comma\" (English)")])

    def swaps_editor():
        def done(text):
            config["talk_swaps"] = ["%s = %s" % (a, b_) for a, b_ in cf_text.parse_swaps(text)]
            save()
            status_var.set("Word swaps: %d saved." % len(config["talk_swaps"]))

        def troll(box):
            box.insert("end", ("" if not box.get("1.0", "end").strip() else chr(10)) + chr(10).join(TROLL_SWAPS))
        text_sheet("Word swaps", "One per line: what it hears = what it types   (them = dem,  are you = r u)",
                   config.get("talk_swaps", []), done, ("Add troll talk", troll))

    _, right = cf_ui.row(b, C, "Word swaps", "Your own swaps: them = dem, you = ya...")
    ttk.Button(right, style="Ghost.TButton", text="Edit", command=swaps_editor).pack(side="right")
    _, right = cf_ui.row(b, C, "Type it in", "Live translation: speak your language, it's typed in another")
    tr_box = ttk.Combobox(right, state="readonly", width=18)
    tr_box.pack(side="right")

    def tr_refresh():
        lang = config.get("talk_language", "en")
        names = ["Same as I speak"] + [core.LANGUAGE_NAME[c] for c in core.translate_targets(lang)]
        tr_box.configure(values=names)
        target = config.get("talk_translate")
        if target not in core.translate_targets(lang):
            config["talk_translate"] = target = None
        tr_box.set(core.LANGUAGE_NAME[target] if target else names[0])

    def tr_changed(*_):
        pick = tr_box.get()
        target = None
        for c, n in core.LANGUAGES:
            if n == pick:
                target = c
        config["talk_translate"] = target
        save()
        voice.set_language(config.get("talk_language", "en"), target)
        eng = core.engine_to_load(config)
        voice.load(eng)
        show_language(flash=True)
        status_var.set(("Live translation: %s \u2192 %s (%s)." % (
            core.LANGUAGE_NAME[config.get("talk_language", "en")], pick, core.ENGINE_SHORT.get(eng, eng)))
            if target else "Typed in the language you speak.")

    tr_box.bind("<<ComboboxSelected>>", tr_changed)
    tr_refresh()

    # (3.14, primalisten / 24ourcity) invite, trade, emotes, bags...
    import cf_commands

    def commands_help():
        _, inner, done = sync_sheet("What you can say", "Say it by itself. In a longer line it stays normal chat.")
        for title, items in cf_commands.HELP:
            card_ = group(inner, title)
            for said, does in items:
                f_ = tk.Frame(card_, bg=C["pan"])
                f_.pack(fill="x", padx=14, pady=4)
                label(f_, said, font=("Segoe UI Semibold", 10), width=34, anchor="w", wraplength=int(270 * S)).pack(side="left", anchor="n")
                label(f_, does, fg=C["mut"], wraplength=int(430 * S)).pack(side="left", anchor="w")
        done()

    def own_commands():
        def done(text):
            config["talk_own_commands"] = ["%s = %s" % (a, b_) for a, b_ in cf_commands.parse_custom(text)]
            save()
            bad = cf_commands.bad_lines(text)
            status_var.set("My commands: %d saved.%s" % (len(config["talk_own_commands"]),
                           "  Left out: %s (it needs = and a /)" % bad[0][:40] if bad else ""))
        text_sheet("My commands", "One per line: what you say = what WoW gets, starting with a /   (mount up = /cast Pinto)",
                   config.get("talk_own_commands", []), done)

    b = group(pc, "Voice commands")
    toggles(b, [("Voice commands", commands_var, "Say \"invite\", \"emote wave\" or \"bags\" by itself"),
                ("Send commands right away", now_var, "Invite, mark skull or wave don't wait for your tap. Normal lines still do")])
    _, right = cf_ui.row(b, C, "What you can say", "The whole list (English)")
    ttk.Button(right, style="Ghost.TButton", text="Show", command=commands_help).pack(side="right")
    _, right = cf_ui.row(b, C, "My commands", "Your own, in any language: mount up = /cast Pinto")
    ttk.Button(right, style="Ghost.TButton", text="Edit", command=own_commands).pack(side="right")
    show_language()
    tk.Frame(pc, bg=C["bg"], height=int(18 * S)).pack(fill="x")

    # ================= PHONE (3.17) =================
    import cf_phone
    import cf_web
    pf = make_page("phone", "Phone", "\uE8EA")
    link = cf_phone.Link(os.path.dirname(core.config_path()), PhoneHost(pads), core.note)
    globals_box["phone_link"] = link
    phone_box = group(pf, "Your phone")
    phone_sheet = {"tick": None}

    def phone_paint():
        cf_ui.clear(phone_box)
        found = link.phones()
        if not found:
            _, right = cf_ui.row(phone_box, C, "Talk and press buttons from your phone", "Android, iPhone or iPad")
            ttk.Button(right, text="Connect a phone", style="Accent.TButton", command=phone_connect).pack(side="right")
        for p in found:
            f, right = cf_ui.row(phone_box, C, p["name"])
            tk.Label(f.line, text="\u25cf", fg=C["grn"] if p["on"] else C["dim"], bg=C["pan"], font=("Segoe UI", 9)).pack(
                side="left", before=f.title, padx=(0, 8))
            label(f.line, "Connected" if p["on"] else "Open its page and it connects by itself" if p.get("web") else "Open CF Voice on it and it connects by itself", fg=C["dim"],
                  font=("Segoe UI", 9)).pack(side="left", padx=(10, 0))
            cf_ui.icon_button(right, "\uE711", lambda i=p["id"]: link.forget(i), C, C["red"], "Remove").pack(side="right")
        if found:
            phone_more.pack(side="left")
        else:
            phone_more.pack_forget()

    phone_row = buttons_row(pf)
    phone_more = ttk.Button(phone_row, text="Connect another phone", style="Ghost.TButton", command=lambda: phone_connect())
    b = group(pf, "What it does")
    for title, text in (("Talk", "Hold the big button on the phone and speak. On an iPhone you speak with its keyboard's microphone"),
                        ("Buttons", "Invite, trade, target marks, emotes, bags, map and your own commands"),
                        ("Type", "Write a line on the phone and it goes into WoW chat")):
        f_ = tk.Frame(b, bg=C["pan"])
        f_.pack(fill="x", padx=14, pady=5)
        label(f_, title, font=("Segoe UI Semibold", 10), width=9, anchor="w").pack(side="left", anchor="n")
        label(f_, text, fg=C["mut"], wraplength=int(480 * S)).pack(side="left", anchor="w")
    tk.Frame(pf, bg=C["bg"], height=int(18 * S)).pack(fill="x")

    def phone_connect():
        """Drawn over the window: how to get the app, then the six digits, then "connected"."""
        sh, inner, done = sync_sheet("Connect a phone", "The phone and this PC need to be on the same Wi-Fi or home network.")
        link.pair()
        body = tk.Frame(inner, bg=C["bg"])
        body.pack(fill="both", expand=True)
        shown = {"what": None, "apple": False}

        def fresh():
            for w in body.winfo_children():
                w.destroy()

        def kind(apple):
            """Android or iPhone: another code, and another way in."""
            shown["apple"], shown["what"] = apple, None
            shown["bad"] = link.pair_web() if apple else link.pair()
            look()

        def looking():
            fresh()
            which = tk.Frame(body, bg=C["bg"])
            which.pack(fill="x", padx=26, pady=(0, int(10 * S)))
            for t, apple in (("Android", False), ("iPhone or iPad", True)):
                ttk.Button(which, text=t, style="Accent.TButton" if apple == shown["apple"] else "Ghost.TButton",
                           command=lambda a=apple: a != shown["apple"] and kind(a)).pack(side="left", padx=(0, 8))
            top_ = tk.Frame(body, bg=C["bg"])
            top_.pack(fill="x", padx=26, pady=(6, 0))
            page_ = link.web.address() if shown["apple"] else None
            if page_:
                rows = cf_web.qr(page_)
            else:
                rows = [[bits >> (len(cf_phone.APP_QR) - 1 - x) & 1 for x in range(len(cf_phone.APP_QR))] for bits in cf_phone.APP_QR]
            if page_ or not shown["apple"]:
                px, n = max(3, int(round(3.6 * S))), len(rows)
                side_ = (n + 8) * px
                qr = tk.Canvas(top_, width=side_, height=side_, bg="#ffffff", highlightthickness=0, bd=0)
                qr.pack(side="left")
                for y, row_ in enumerate(rows):
                    for x, on_ in enumerate(row_):
                        if on_:
                            qr.create_rectangle((x + 4) * px, (y + 4) * px, (x + 5) * px, (y + 5) * px, fill="#0b0e14", width=0)
            else:
                label(top_, shown["bad"] or "This PC isn't on a network. Connect it to your Wi-Fi or router first.", fg=C["gold"],
                      font=("Segoe UI", 11), wraplength=int(620 * S)).pack(anchor="w")
                return
            steps = tk.Frame(top_, bg=C["bg"])
            steps.pack(side="left", fill="both", expand=True, padx=(int(24 * S), 0))
            for i, (t, more) in enumerate((("If Windows asks, press Allow", "Windows wants to know once if your iPhone may reach CF Voice. Didn't ask? Go on."),
                                           ("Point your iPhone's camera at this code", "Tap the link. A page with the talk button and all commands opens in Safari."),
                                           ("Tap Share, then Add to Home Screen", "Now it opens like an app. This code is only for you: don't share a picture of it."))
                                          if shown["apple"] else
                                          (("Point your phone's camera at this code", "It downloads the CF Voice app (Android 8 or newer). Have it already? Skip this."),
                                           ("Open the file on your phone", "Android asks once if you trust it, because it isn't from the Play Store."),
                                           ("Open CF Voice on your phone", "It finds this PC by itself.")), 1):
                f_ = tk.Frame(steps, bg=C["bg"])
                f_.pack(fill="x", pady=(0, int(12 * S)))
                label(f_, str(i), fg=C["gold"], font=("Georgia", 15, "bold"), width=2, anchor="w").pack(side="left", anchor="n")
                t_ = tk.Frame(f_, bg=C["bg"])
                t_.pack(side="left", fill="x", expand=True)
                label(t_, t, font=("Segoe UI Semibold", 11), wraplength=int(360 * S)).pack(anchor="w")
                label(t_, more, fg=C["mut"], font=("Segoe UI", 9), wraplength=int(360 * S)).pack(anchor="w")
            if shown["apple"]:
                card_ = group(body, "Waiting for your iPhone...")
                label(card_, "The page doesn't open?", font=("Segoe UI Semibold", 10)).pack(anchor="w", padx=14, pady=(8, 2))
                label(card_, "Same Wi-Fi, not the guest one, and no VPN on. Then press Start, type Allow an app through Windows Firewall, "
                             "and tick Private and Public for CFButtonsAndVoice.", fg=C["mut"], font=("Segoe UI", 9),
                      wraplength=int(700 * S)).pack(anchor="w", padx=14, pady=(0, 10))
                return
            card_ = group(body, "Looking for your phone...")
            f_, right_ = cf_ui.row(card_, C, "Doesn't show up?", "The phone shows its address under Can't find your PC. This also works over Tailscale")
            at = tk.Entry(right_, bg=C["pan2"], fg=C["ink"], insertbackground=C["ink"], relief="flat", width=18, font=("Segoe UI", 10))
            say_ = label(card_, "", fg=C["gold"], font=("Segoe UI", 9), wraplength=int(600 * S))
            shown["said"] = None

            def go(_=None):
                bad = link.call(at.get())
                say(bad or link.pairing()["said"] or "")

            def say(text):
                if text and text != say_.cget("text"):
                    say_.configure(text=text)
                    say_.pack(anchor="w", padx=14, pady=(0, 8))
                    done()

            ttk.Button(right_, text="Try", style="Ghost.TButton", command=go).pack(side="right", padx=(8, 0))
            at.pack(side="right", ipady=4)
            label(right_, "Address on your phone", fg=C["dim"], font=("Segoe UI", 9)).pack(side="right", padx=(0, 8))
            at.bind("<Return>", go)
            shown["say"] = say

        def number(now):
            fresh()
            label(body, "Does %s show the same number?" % now["name"], font=("Segoe UI Semibold", 13)).pack(pady=(int(34 * S), 0))
            label(body, "%s %s" % (now["digits"][:3], now["digits"][3:]), fg=C["gold"], font=("Segoe UI Semibold", 46)).pack(pady=int(18 * S))
            f_ = tk.Frame(body, bg=C["bg"])
            f_.pack()

            def yes():
                f_.destroy()
                label(body, "Now press Yes on your phone too", fg=C["mut"], font=("Segoe UI", 11)).pack()
                link.answer(True)

            ttk.Button(f_, text="Yes, connect it", style="Accent.TButton", command=yes).pack(side="left", ipadx=8, ipady=3)
            ttk.Button(f_, text="No", style="Ghost.TButton", command=lambda: link.answer(False)).pack(side="left", padx=(10, 0), ipadx=8, ipady=3)

        def finished(good):
            fresh()
            label(body, "\uE73E" if good else "\uE711", fg=C["grn"] if good else C["gold"], font=("Segoe MDL2 Assets", 40)).pack(pady=(int(44 * S), 12))
            label(body, "Connected" if good else "Not connected", font=("Segoe UI Semibold", 17)).pack()
            label(body, ("Tap the talk button on your iPhone, then the microphone on its keyboard." if shown["apple"] else
                         "Hold the big button on your phone and speak.") if good else
                  "It was turned down. Nothing was saved." if link.pairing()["end"] == "no" else
                  "No phone answered. Is it on the same Wi-Fi (not the guest one), with CF Voice open on it and no VPN on?",
                  fg=C["mut"], font=("Segoe UI", 11), wraplength=int(620 * S)).pack(pady=(4, 18))
            f_ = tk.Frame(body, bg=C["bg"])
            f_.pack()
            if not good:
                ttk.Button(f_, text="Try again", style="Accent.TButton", command=lambda: kind(shown["apple"])).pack(side="left", padx=(0, 10))
            ttk.Button(f_, text="Done", style="Accent.TButton" if good else "Ghost.TButton", command=sh.destroy).pack(side="left")

        def look():
            """What the page shows follows the link."""
            now = link.pairing()
            want = ("done" if now["end"] == "done" else "number " + now["digits"] if now["digits"] else
                    "look" if now["on"] and now["end"] != "no" else "no")
            if want != shown["what"]:
                shown["what"] = want
                {"done": lambda: finished(True), "look": looking, "no": lambda: finished(False)}.get(want, lambda: number(now))()
                done()
            if want == "look" and not shown["apple"] and now["said"] != shown["said"]:  # (how the typed address is doing)
                shown["said"] = now["said"]
                shown["say"](now["said"])

        phone_sheet["tick"] = look
        sh.bind("<Destroy>", lambda e: e.widget is sh and (phone_sheet.update(tick=None), link.pair(False), phone_paint()))
        look()

    def phone_tick():
        if phone_sheet["tick"]:
            phone_sheet["tick"]()

    globals_box["phone"], globals_box["phone_tick"], globals_box["phone_connect"] = phone_paint, phone_tick, phone_connect
    phone_paint()

    # ================= BACK BUTTONS =================
    import cf_binds
    import cf_mirror
    import cf_hide
    import cf_wowwatch
    pbk = make_page("back", "Back Buttons", "\uE7FC")
    en_var = tk.BooleanVar(value=config.get("enabled", True))
    if art.ok:
        on_button = cf_ui.Switch(pages["back"]["head"], art, en_var, lambda: toggle())
    else:
        on_button = ttk.Checkbutton(pages["back"]["head"], variable=en_var, command=lambda: toggle())
    on_button.pack(side="right")
    label(pages["back"]["head"], var=on_var, fg=C["mut"]).pack(side="right", padx=(0, 8))
    globals_box["on_button"] = on_button
    label(pbk, var=devices_var, fg=C["dim"], font=("Segoe UI", 9)).pack(anchor="w", padx=28)
    back_box = group(pbk, "Your back buttons")
    # (3.11) each back button's chip lights while it's held - see it work before WoW
    chip_box = {"w": {}, "held": set()}

    def paint_chips():
        for n, w in chip_box["w"].items():
            on = n in chip_box["held"]
            w.configure(fg=C["bg"] if on else C["ink"], bg=C["gold"] if on else C["pan2"])

    def chip_held(guid, model, button, down):
        e = cf_binds.match_entry(config["buttons"], guid, model, button)
        if e:
            (chip_box["held"].add if down else chip_box["held"].discard)(e.get("name"))
            paint_chips()

    globals_box["chip_held"] = chip_held
    bar = buttons_row(pbk)
    press_lab = label(pbk, var=press_var, fg=C["dim"], font=("Segoe UI", 9))
    press_var.trace_add("write", lambda *_: press_lab.pack(anchor="w", padx=28, pady=(8, 0), after=bar)
                        if press_var.get() else press_lab.pack_forget())

    # (3.11) virtual controller: back buttons acting as LT / RT / LT + LB ... (Steam Input style)
    vcard = group(pbk, "Virtual controller")
    vpad_var = tk.BooleanVar(value=config.get("virtual_pad", False))
    cf_ui.toggle_row(vcard, C, art, "Use a virtual controller", vpad_var, lambda: vpad_changed(),
                     "Needed for back buttons that act as LT / RT / LT + LB... WoW gets a copy of your controller; "
                     "the real one is hidden from games while this app runs.")
    vstat_var = tk.StringVar(value="")
    vf, vright = cf_ui.row(vcard, C, "")
    vf.title.configure(textvariable=vstat_var, fg=C["mut"], font=("Segoe UI", 9), wraplength=int(330 * S), justify="left")
    ttk.Button(vright, style="Ghost.TButton", text="Show my controller", command=lambda: show_mine()).pack(side="right")
    mirror = cf_mirror.Mirror()
    # (3.11, owner: "Add install button") the two free drivers it needs, one click
    import cf_drivers
    inst = {"busy": False, "q": queue.Queue()}
    inst_btn = ttk.Button(vright, style="Accent.TButton", text="Install Drivers", command=lambda: install_drivers())

    def drivers_shown():
        miss = cf_drivers.missing() if sys.platform == "win32" else []
        if miss and not inst["busy"]:
            inst_btn.pack(side="right", padx=(0, 6))
        else:
            inst_btn.pack_forget()
        return miss

    def install_drivers():
        if inst["busy"]:
            return
        inst["busy"] = True
        inst_btn.configure(state="disabled")

        def work():
            problems = cf_drivers.install_missing(lambda t: inst["q"].put(("say", t)))
            inst["q"].put(("done", problems))
        threading.Thread(target=work, daemon=True).start()

    def install_tick():
        try:
            while True:
                what, val = inst["q"].get_nowait()
                if what == "say":
                    vstat_var.set(val)
                else:
                    inst["busy"] = False
                    inst_btn.configure(state="normal")
                    left = drivers_shown()
                    if val:
                        vstat_var.set(" ".join(val))
                    elif left:
                        vstat_var.set("Still missing: %s." % ", ".join(d["name"] for d in left))
                    else:
                        vstat_var.set("Drivers installed. If an installer asked to restart Windows, do that first.")
                        if config.get("virtual_pad"):
                            vpad_start()
                    core.note("driver install: %s" % (val or "ok"))
        except queue.Empty:
            pass
        root.after(300, install_tick)

    root.after(300, install_tick)
    missing_now = drivers_shown()
    if missing_now:
        vstat_var.set("Needs %s (free, by Nefarius)." % " and ".join(d["name"] for d in missing_now))
    else:
        vstat_var.set("On" if config.get("virtual_pad") else "Off")

    def vpad_start():
        if mirror.on():
            return
        if not vpad_try() and cf_hide.cli() and cf_hide.leftover():
            cf_hide.show_all()  # (3.12.6: a copy that died left it hidden, and there's no virtual pad now)

    def vpad_try():
        exe = os.path.abspath(sys.executable)
        if drivers_shown():
            vstat_var.set("Needs %s first: Install Drivers." % " and ".join(d["name"] for d in cf_drivers.missing()))
            return False
        problem = cf_hide.setup(exe)
        if problem:
            vstat_var.set(problem)
            return False
        # (the real pads are listed BEFORE the virtual one exists: it must never end up hidden too)
        paths = cf_hide.wanted()
        if not mirror.start():
            vstat_var.set(mirror.problem)
            return False
        pads.mirror = mirror
        try:
            cf_hide.hide(paths)
        except Exception as err:
            core.note("hiding failed: %s" % err)
        hide_box["paths"] = set(paths)
        core.note("virtual controller on; hid %d controller part(s) from games" % len(paths))
        vstat_var.set("On: WoW sees the virtual controller (real one hidden).")
        if not paths:
            vstat_var.set("On. No real controller found yet: it's hidden as soon as it turns on.")
        return True

    hide_box = {"paths": set(), "busy": False, "fails": 0}

    def vpad_lost():
        """(3.12.6) The virtual pad died, or nothing copies onto it any more: the real one must come
        back, or no controller works at all. Tried again after 10 s, three times at most."""
        why = mirror.problem or "The controller reader stopped."
        core.note("virtual controller lost: %s" % why)
        vpad_stop()
        hide_box["fails"] += 1
        again = pads.is_alive() and hide_box["fails"] <= 3
        vstat_var.set("The virtual controller stopped, so WoW sees your real one again. "
                      + ("Trying again in 10 seconds." if again else "Close CF Voice and open it again to use it."))
        if again:
            root.after(10000, lambda: vpad_start() if config.get("virtual_pad") and not pads.asleep else None)

    def show_mine():
        """Show my controller: with the virtual one still on, the real one would be hidden again."""
        if vpad_var.get():
            vpad_var.set(False)
            vpad_changed()
        ok = cf_hide.show_all()
        vstat_var.set("WoW sees your real controller again. The virtual controller is off." if ok else
                      "HidHide is busy with another program. Close its window and press this again.")

    def rehide():
        """(owner's Scuf, 12-17) a wireless pad that wakes up or reconnects comes back with a new id:
        every 3 s while the virtual controller is on, hide whatever real pads are there now."""
        if hide_box["busy"] or not mirror.on():
            return
        if not mirror.works() or not pads.is_alive():
            vpad_lost()
            return
        hide_box["busy"] = True

        def work():
            try:
                want = set(cf_hide.wanted())
                if mirror.on() and want and (want != hide_box["paths"] or not cf_hide.is_hidden(want)) \
                        and cf_hide.hide(sorted(want), mirror.on):
                    core.note("virtual controller: hid %d controller part(s) again (a pad came back)" % len(want))
                    hide_box["paths"] = want
            except Exception as err:
                core.note("rehide failed: %s" % err)
            finally:
                hide_box["busy"] = False
        threading.Thread(target=work, daemon=True).start()

    globals_box["rehide"] = rehide

    def vpad_stop():
        pads.mirror = None
        mirror.stop()
        cf_hide.show_all()
        hide_box["paths"] = set()
        vstat_var.set("Off")

    def vpad_changed():
        config["virtual_pad"] = bool(vpad_var.get())
        save()
        if config["virtual_pad"]:
            vpad_start()
        else:
            vpad_stop()

    def turn_on_vpad():
        """(owner 12-17: set it up but the modifier didn't work - Virtual Controller was still off)
        Acts as needs the virtual controller: an Acts as saved turns it on."""
        if not config.get("virtual_pad"):
            vpad_var.set(True)
            vpad_changed()

    globals_box["vpad_stop"] = vpad_stop
    if config.get("virtual_pad") and not (config.get("open_with_wow") and not cf_wowwatch.wow_running()):
        root.after(2500, vpad_start)  # (after the real pads are found, so the new one is ours)
    elif cf_hide.cli() and cf_hide.leftover():
        cf_hide.show_all()  # (left on by a crash: show the real controller again)

    # timing (Steam Input's long press time / double press gap)
    tcard = group(pbk, "Timing")
    _, right = cf_ui.row(tcard, C, "Long press after")
    long_box = ttk.Combobox(right, values=["150 ms", "200 ms", "250 ms", "300 ms", "400 ms", "500 ms", "700 ms", "1000 ms"], width=8, state="readonly")
    long_box.set("%d ms" % config.get("long_ms", cf_binds.LONG_MS))
    long_box.pack(side="right")
    _, right = cf_ui.row(tcard, C, "Double press within")
    dbl_box = ttk.Combobox(right, values=["100 ms", "120 ms", "150 ms", "200 ms", "250 ms", "300 ms", "400 ms"], width=8, state="readonly")
    dbl_box.set("%d ms" % config.get("double_ms", cf_binds.DOUBLE_MS))
    dbl_box.pack(side="right")

    def times_changed(_=None):
        config["long_ms"] = int(long_box.get().split()[0])
        config["double_ms"] = int(dbl_box.get().split()[0])
        save()

    long_box.bind("<<ComboboxSelected>>", times_changed)
    dbl_box.bind("<<ComboboxSelected>>", times_changed)
    tk.Frame(pbk, bg=C["bg"], height=int(18 * S)).pack(fill="x")

    # ================= GYRO =================
    import cf_gyro
    pg_ = make_page("gyro", "Gyro Aim", "\uE7AD")
    gyro_status = tk.StringVar(value="Looking for a motion controller...")
    label(pg_, var=gyro_status, fg=C["dim"], font=("Segoe UI", 9)).pack(anchor="w", padx=28)
    gb = group(pg_, "Gyro")
    _, right = cf_ui.row(gb, C, "Gyro on", "Turn the controller to move the mouse (Steam Input's Gyro to Mouse, "
                                           "without Steam). In Controller Forever: Party > Healing Stick > Moves With: "
                                           "Gyro. If Steam Input also has gyro on, turn one of them off.")
    mode_box = ttk.Combobox(right, values=[t for _, t in cf_gyro.MODES], state="readonly", width=22)
    mode_box.set(dict(cf_gyro.MODES).get(config.get("gyro_mode", "off"), "Off"))
    mode_box.pack(side="right")
    _, right = cf_ui.row(gb, C, "Gyro button", "For \"while held\" / \"turns it on / off\". A back button with no key is best.")
    gbtn_var = tk.StringVar(value=(config.get("gyro_button") or {}).get("label", "None"))
    ttk.Button(right, style="Ghost.TButton", textvariable=gbtn_var, command=lambda: learn_gyro()).pack(side="right")
    _, right = cf_ui.row(gb, C, "Speed", "Mouse pixels for each degree you turn")
    speed_box = ttk.Combobox(right, values=["4", "8", "12", "16", "20", "24", "32", "40", "48", "64"], state="readonly", width=6)
    speed_box.set("%g" % config.get("gyro_speed", 16))
    speed_box.pack(side="right")
    _, right = cf_ui.row(gb, C, "Left / right with")
    axis_box = ttk.Combobox(right, values=["Turn (yaw)", "Lean (roll)"], state="readonly", width=12)
    axis_box.set("Lean (roll)" if config.get("gyro_axis") == "roll" else "Turn (yaw)")
    axis_box.pack(side="right")
    gx_var = tk.BooleanVar(value=config.get("gyro_invert_x", False))
    gyy_var = tk.BooleanVar(value=config.get("gyro_invert_y", False))
    gwow_var = tk.BooleanVar(value=config.get("gyro_wow_only", True))
    gcenter_var = tk.BooleanVar(value=config.get("gyro_center", True))
    gclamp_var = tk.BooleanVar(value=config.get("gyro_clamp", True))

    def gyro_changed(*_):
        config["gyro_mode"] = {t: k for k, t in cf_gyro.MODES}.get(mode_box.get(), "off")
        config["gyro_speed"] = float(speed_box.get())
        config["gyro_axis"] = "roll" if axis_box.get().startswith("Lean") else "yaw"
        config["gyro_invert_x"], config["gyro_invert_y"] = bool(gx_var.get()), bool(gyy_var.get())
        config["gyro_wow_only"] = bool(gwow_var.get())
        config["gyro_center"], config["gyro_clamp"] = bool(gcenter_var.get()), bool(gclamp_var.get())
        save()

    for box in (mode_box, speed_box, axis_box):
        box.bind("<<ComboboxSelected>>", gyro_changed)
    gb = group(pg_, "Feel")
    cf_ui.toggle_row(gb, C, art, "Invert left / right", gx_var, gyro_changed)
    cf_ui.toggle_row(gb, C, art, "Invert up / down", gyy_var, gyro_changed)
    cf_ui.toggle_row(gb, C, art, "Only in WoW", gwow_var, gyro_changed, "Your desktop mouse stays still")
    cf_ui.toggle_row(gb, C, art, "Start in the middle", gcenter_var, gyro_changed,
                     "When gyro comes on, the pointer starts in the middle of WoW")
    cf_ui.toggle_row(gb, C, art, "Stay inside WoW", gclamp_var, gyro_changed, "The pointer can't slide onto other screens")
    _, right = cf_ui.row(gb, C, "Calibrate", "If the mouse creeps by itself: lay the controller still and press Calibrate")
    ttk.Button(right, style="Ghost.TButton", text="Calibrate", command=lambda: (gyro.calibrate(), status_var.set(
        "Calibrating: leave the controller lying still for 2 seconds..."))).pack(side="right")
    tk.Frame(pg_, bg=C["bg"], height=int(18 * S)).pack(fill="x")

    def learn_gyro():
        pads.learning = "gyro"
        learn_box["deadline"] = time.time() + 10
        status_var.set("Press the button that turns gyro on... (10 s)")

    def gyro_learned(guid, device, button, kind, label_):
        config["gyro_button"] = {"guid": guid, "device": device, "button": button, "label": label_}
        gbtn_var.set(label_)
        if config.get("gyro_mode") not in ("button", "toggle"):
            mode_box.set(dict(cf_gyro.MODES)["button"])
        gyro_changed()
        status_var.set("Gyro button: %s." % label_)

    globals_box["gyro_learned"] = gyro_learned
    wow_cache = {"t": 0, "v": False}

    def gyro_on():
        mode = config.get("gyro_mode", "off")
        if mode == "off":
            return False
        if mode == "rt":
            on = any(d.get("rt") for d in pads.devices.values())
        elif mode == "lt":
            on = any(d.get("lt") for d in pads.devices.values())
        elif mode == "button":
            on = pads.gyro_held
        elif mode == "toggle":
            on = pads.gyro_toggled
        else:
            on = True
        if on and config.get("gyro_wow_only", True):
            now = time.time()
            if now - wow_cache["t"] > 0.5:
                wow_cache["t"], wow_cache["v"] = now, wow_in_front()
            on = wow_cache["v"]
        return on

    def gyro_in_wow():
        now = time.time()
        if now - wow_cache["t"] > 0.5:
            wow_cache["t"], wow_cache["v"] = now, wow_in_front()
        return wow_cache["v"]

    gyro = cf_gyro.Gyro(config, gyro_on, gyro_in_wow)
    if sys.platform == "win32":
        gyro.start()
    globals_box["gyro"] = gyro

    # ================= SYNC (3.12, owner 12-19: one setup on a laptop and a handheld) =================
    import cf_sync
    from tkinter import filedialog
    ps = make_page("sync", "Sync", "\uE895")
    sync_on = tk.BooleanVar(value=config.get("sync_on", False))
    sync_box = {"accounts": None, "ask": None, "shown": None, "last": None, "undo": None, "found": None}
    syncer = cf_sync.Sync(os.path.dirname(core.config_path()), cf_sync.device_name(), cf_wowwatch.wow_running)

    def sync_where():
        """(the watch's thread) the shared folder and the game's account folder, or None while off."""
        if not config.get("sync_on") or not config.get("sync_folder"):
            return None, None
        if not sync_box["accounts"]:
            sync_box["accounts"] = cf_sync.accounts_dir(config.get("sync_wow") or cf_sync.find_wow())
        return config["sync_folder"], sync_box["accounts"]

    watch = cf_sync.Watch(syncer, sync_where, lambda res, did, others: pads.out.put(("sync", res, did, others)),
                          lambda what, d: pads.out.put(("sync_say", what, d)))

    def sync_changed():
        config["sync_on"] = bool(sync_on.get())
        if config["sync_on"] and frozen and not autostart_var.get():
            autostart_var.set(True)  # (it has to be running to see WoW close)
            app_changed()
        core.save_config(config)
        sync_paint()
        watch.now()

    def sync_pick_folder():
        start = config.get("sync_folder") or os.environ.get("OneDriveConsumer") or os.path.expanduser("~")
        got = filedialog.askdirectory(parent=root, title="Pick the shared folder (the same one on both devices)",
                                      initialdir=start, mustexist=True)
        if got:
            sync_use(got)

    def sync_use(got):
        got = cf_sync.tidy_pick(got)
        if cf_sync.accounts_dir(got):
            status_var.set("That's inside the WoW folder. Pick one both devices share, like a folder in OneDrive.")
            return
        config["sync_folder"] = got
        sync_box["ask"], sync_box["shown"], sync_box["last"] = None, None, None
        sync_on.set(True)
        sync_changed()

    def sync_pick_wow():
        got = filedialog.askdirectory(parent=root, title="Pick your World of Warcraft folder", mustexist=True,
                                      initialdir=config.get("sync_wow") or sync_box["found"] or "C:/")
        if not got:
            return
        if not cf_sync.accounts_dir(got):
            status_var.set("No WoW Forever settings in there. Pick the World of Warcraft folder, and log in once first.")
            return
        config["sync_wow"], sync_box["accounts"] = os.path.normpath(got), None
        core.save_config(config)
        sync_paint()
        watch.now()

    b = group(ps, "One setup on two devices")
    cf_ui.toggle_row(b, C, art, "Sync my setup", sync_on, sync_changed,
                     "Your Controller Forever binds, wheels, loadouts, layout and settings, for all your characters. "
                     "Saved to the shared folder when you close WoW; the other device picks it up while its WoW is closed.")
    f, right = cf_ui.row(b, C, "First time?")
    label(f.left, "Which folder to pick, on both devices", fg=C["dim"], font=("Segoe UI", 9)).pack(anchor="w")
    ttk.Button(right, text="How to set it up", style="Ghost.TButton", command=lambda: sync_howto()).pack(side="right")
    f, right = cf_ui.row(b, C, "Shared folder", "A folder both devices have, like one in OneDrive or Dropbox. Pick the same one on both.")
    ttk.Button(right, text="Choose", style="Ghost.TButton", command=sync_pick_folder).pack(side="right")
    sync_cloud = cf_sync.my_cloud()
    cloud_btn = ttk.Button(right, text="Use my %s" % (sync_cloud[0] if sync_cloud else ""), style="Accent.TButton",
                           command=lambda: sync_use(sync_cloud[1]))
    sync_folder_l = label(f.left, "", fg=C["dim"], font=("Segoe UI", 9))
    sync_folder_l.pack(anchor="w")
    f, right = cf_ui.row(b, C, "WoW folder", "Found by itself. Change it if it's the wrong one.")
    ttk.Button(right, text="Change", style="Ghost.TButton", command=sync_pick_wow).pack(side="right")
    sync_wow_l = label(f.left, "", fg=C["dim"], font=("Segoe UI", 9))
    sync_wow_l.pack(anchor="w")

    sync_rest = tk.Frame(ps, bg=C["bg"])
    sync_rest.pack(fill="x")
    ask_edge = tk.Frame(sync_rest, bg=C["gold"])
    ask_card = tk.Frame(ask_edge, bg=C["pan"])
    ask_card.pack(fill="x", padx=1, pady=1)
    ask_title = label(ask_card, "", font=("Segoe UI Semibold", 12))
    ask_title.pack(anchor="w", padx=14, pady=(12, 2))
    ask_text = label(ask_card, "", fg=C["mut"], wraplength=int(540 * S))
    ask_text.pack(anchor="w", padx=14)
    ask_row = tk.Frame(ask_card, bg=C["pan"])
    ask_row.pack(anchor="w", padx=14, pady=(10, 12))
    ask_other = ttk.Button(ask_row, style="Accent.TButton", command=lambda: sync_answer(True))
    ask_other.pack(side="left")
    ask_this = ttk.Button(ask_row, style="Ghost.TButton", command=lambda: sync_answer(False))
    ask_this.pack(side="left", padx=8)
    b = group(sync_rest, "Right now")
    f, right = cf_ui.row(b, C, "")
    sync_dot = tk.Label(f.line, text="\u25cf", fg=C["dim"], bg=b["bg"], font=("Segoe UI", 10))
    sync_dot.pack(side="left", before=f.title)
    f.title.pack_configure(padx=(8, 0))
    sync_now_l = f.title
    ttk.Button(right, text="Check now", style="Ghost.TButton", command=lambda: watch.now()).pack(side="right")
    f, right = cf_ui.row(b, C, "Earlier setups", "Every setup a sync replaced on this device (the last 30), and the one from before "
                                                 "you turned Sync on, which is kept for good. The other device gets what you put back.")
    undo_btn = ttk.Button(right, text="Undo the last one", style="Ghost.TButton", command=lambda: sync_undo())
    undo_btn.pack(side="right")
    old_btn = ttk.Button(right, text="Show all", style="Ghost.TButton", command=lambda: sync_earlier())
    old_btn.pack(side="right", padx=6)
    undo_l = label(f.left, "", fg=C["dim"], font=("Segoe UI", 9))
    undo_l.pack(anchor="w")
    label(ps, "Before you switch devices: log out or close WoW on the first one, then wait for the green dot on the other.",
          fg=C["dim"], font=("Segoe UI", 9), wraplength=int(570 * S)).pack(anchor="w", padx=28, pady=(12, 0))
    tk.Frame(ps, bg=C["bg"], height=int(18 * S)).pack(fill="x")

    def sync_paint(text=None, color=None):
        have_f = config.get("sync_folder")
        unknown = have_f and not cf_sync.cloud_kind(have_f) and not syncer.state.get("met")
        sync_folder_l.configure(text=cf_sync.short(have_f or "Not picked yet") + (
            "\nNot a OneDrive / Dropbox folder: something has to copy it to your other device" if unknown else ""),
            fg=C["gold"] if unknown else C["dim"])
        if sync_cloud and not have_f:
            cloud_btn.pack(side="right", padx=6)
        else:
            cloud_btn.pack_forget()
        if not config.get("sync_wow") and not sync_box["found"]:
            sync_box["found"] = cf_sync.find_wow()
        sync_wow_l.configure(text=cf_sync.short(config.get("sync_wow") or sync_box["found"] or "Not found: press Change"))
        if not config.get("sync_on"):
            text, color, sync_box["ask"] = "Off", C["dim"], None
        elif not config.get("sync_folder"):
            text, color = "Pick a shared folder to start", C["gold"]
        sync_now_l.configure(text=text or "Checking...")
        sync_dot.configure(fg=color or C["gold"])
        if sync_box["ask"]:
            ask_edge.pack(fill="x", padx=26, pady=(16, 0), before=sync_rest.winfo_children()[1])
        else:
            ask_edge.pack_forget()
        have = []
        if config.get("sync_on") and sync_box["accounts"] and os.path.isdir(sync_box["accounts"]):
            for a in cf_sync.Sync.accounts_here(sync_box["accounts"]):
                have += [(n, a) for n in syncer.backups(a)[:1]]
        sync_box["undo"] = max(have)[1] if have else None
        undo_btn.state(["!disabled" if have else "disabled"])
        kept = any(os.path.isdir(syncer._shed(a)) for a in (cf_sync.Sync.accounts_here(sync_box["accounts"])
                   if sync_box["accounts"] and os.path.isdir(sync_box["accounts"]) else []))
        old_btn.state(["!disabled" if kept else "disabled"])
        undo_l.configure(text="Kept on this device" if kept else "Nothing here yet")

    def sync_answer(other):
        a = sync_box["ask"]
        if a:
            pick, drop = sync_box["sides"] if other else sync_box["sides"][::-1]
            if cf_sync.nearly_empty(pick, drop) and not messagebox.askyesno(
                    "Sync", "That one looks nearly empty:\n%s\n\nThe other one:\n%s\n\nUse the nearly empty one on both devices?"
                    % (cf_sync.about(pick), cf_sync.about(drop)), default="no", icon="warning", parent=root):
                return
            sync_box["ask"], sync_box["shown"] = None, None
            sync_paint("Working...")
            watch.now(lambda s, folder, acc: s.choose(folder, acc, a, other))

    def sync_undo():
        a = sync_box["undo"]
        if a and not sync_busy():
            sync_paint("Working...")
            watch.now(lambda s, folder, acc: s.undo(acc, a))

    def sync_busy():
        if cf_wowwatch.wow_running():
            status_var.set("Close WoW first: it writes its own setup over this one when it closes.")
            return True
        return False

    def sync_sheet(title, hint):
        """A page drawn over the window with a back arrow and its own scrolling; returns (sheet, inside, done)."""
        sh = tk.Frame(root, bg=C["bg"])
        sh.place(x=0, y=0, relwidth=1, relheight=1)
        hd = tk.Frame(sh, bg=C["bg"])
        hd.pack(fill="x", padx=26, pady=(18, 4))
        back_ = tk.Label(hd, text="\uE72B", font=("Segoe MDL2 Assets", 12), fg=C["mut"], bg=C["bg"], cursor="hand2")
        back_.pack(side="left", padx=(0, 10))
        back_.bind("<Button-1>", lambda e: sh.destroy())
        sh.bind("<Escape>", lambda e: sh.destroy())
        sh.focus_set()
        label(hd, title, font=("Segoe UI Semibold", 17)).pack(side="left")
        label(sh, hint, fg=C["mut"]).pack(anchor="w", padx=28, pady=(0, 10))
        holder_ = tk.Frame(sh, bg=C["bg"])
        holder_.pack(fill="both", expand=True, pady=(0, 18))
        cv = tk.Canvas(holder_, bg=C["bg"], highlightthickness=0, bd=0)
        sb = ttk.Scrollbar(holder_, orient="vertical", command=cv.yview, style="CF.Vertical.TScrollbar")
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y", padx=(0, 3))
        cv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(cv, bg=C["bg"])
        item = cv.create_window(0, 0, window=inner, anchor="nw")
        cv.bind("<Configure>", lambda e: cv.itemconfigure(item, width=e.width))
        inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        roll = lambda e: cv.yview_scroll(int(-e.delta / 40), "units") if inner.winfo_height() > cv.winfo_height() else None

        def hear(w):
            w.bind("<MouseWheel>", roll)
            for c in w.winfo_children():
                hear(c)

        return sh, inner, lambda: hear(sh)

    def sync_howto():
        sh, inner, done = sync_sheet("How to set it up", "Both devices need a folder they share. OneDrive is the easiest: it comes with Windows.")
        for title, steps in (
            ("With OneDrive", ("Put CF Voice on both devices and open Sync.",
                               "On both, check OneDrive is signed in with the same Microsoft account (the cloud icon by the clock).",
                               "Press Use my OneDrive on the first device and wait for the green dot.",
                               "Press it on the second one too. It asks which setup you want on both.")),
            ("With Dropbox or Google Drive", ("Install it on both devices and sign in with the same account.",
                                              "Press Choose on both and pick the same folder inside it, for example Dropbox.",
                                              "On the second device, pick which setup you want on both.")),
            ("Good to know", ("Don't pick your WoW folder or the Desktop. WoW itself is found by the app.",
                              "Can't see Use my OneDrive? Sign in to OneDrive, then open CF Voice again, or use Choose.",
                              "Before you switch devices: log out or close WoW on the first one, then wait for the green dot "
                              "on the other. A handheld that sleeps with WoW open may not have sent its changes yet.",
                              "Every setup that gets replaced is kept under Earlier setups."))):
            card_ = group(inner, title)
            for n, t in enumerate(steps, 1):
                f_ = tk.Frame(card_, bg=C["pan"])
                f_.pack(fill="x", padx=14, pady=5)
                label(f_, "\u2022" if title == "Good to know" else str(n), fg=C["gold"], font=("Segoe UI Semibold", 10)).pack(
                    side="left", anchor="n", padx=(0, 10))
                label(f_, t, wraplength=int(680 * S)).pack(side="left", anchor="w")
        done()

    def sync_earlier():
        """Every earlier setup on this device, drawn over the window; Put back brings one here."""
        sh, inner, done = sync_sheet("Earlier setups", "Put one back and both devices get it. The setup you have now is kept here too.")

        def put(a, name):
            if not sync_busy():
                sh.destroy()
                sync_box["ask"], sync_box["shown"] = None, None
                sync_paint("Working...")
                watch.now(lambda s, folder, acc: s.put_back(acc, a, name))

        acc = sync_box["accounts"]
        rows = [(a, syncer.earlier(a)) for a in cf_sync.Sync.accounts_here(acc)]
        rows = [(a, es) for a, es in rows if es]
        for a, es in rows:
            card_ = group(inner, ("Account %s" % a) if len(rows) > 1 else "On this device")
            for e in es:
                f_, right_ = cf_ui.row(card_, C, "Before you turned Sync on" if e["first"] else cf_sync.when(e["time"]))
                label(f_.left, cf_sync.about(e) if e["first"] else cf_sync.about(e).split(", ", 1)[1], fg=C["dim"], font=("Segoe UI", 9)).pack(anchor="w")
                ttk.Button(right_, text="Put back", style="Ghost.TButton",
                           command=lambda a=a, n=e["name"]: put(a, n)).pack(side="right")

        done()

    def sync_result(res, did, others):
        """What the watch found, as one line (and the question card when the player has to pick)."""
        if not config.get("sync_on"):
            return
        found = dict(res)
        if res.get("", ("", ""))[0] == "playing" and res[""][1]:
            core.note("sync: sent while WoW is open (%s)" % res[""][1]["id"])
        if did and did[0] in ("got", "sent"):
            found["answer"] = did
        elif did and did[0] == "undone":
            sync_box["last"] = "Your earlier setup is back"
        elif did and did[0] == "error":
            status_var.set(did[1])
        kinds = {k for k, _ in res.values()}
        if "playing" not in kinds and status_var.get().endswith("Close WoW to get it"):
            status_var.set("")
        asks = [(a, d) for a, (k, d) in res.items() if k == "ask"]
        heads = [d for k, d in res.values() if k in ("same", "sent", "got")]
        for a, (k, d) in found.items():
            if k in ("got", "sent"):
                core.note("sync %s: %s (%s)" % (a, k, d["id"]))
            if k == "got":
                sync_box["last"] = "Got the setup from %s (%s)" % (d["device"], cf_sync.when(d["time"]))
            elif k == "sent" and not (did and did[0] == "undone"):
                sync_box["last"] = "Saved for your other device (%s)" % cf_sync.when(d["time"])
        sync_box["ask"] = asks[0][0] if asks else None
        if asks:
            a, q = asks[0]
            o, small = q["other"], q["why"] == "small"
            many = "  \u00b7  account %s" % a if len(res) > 1 else ""
            ask_title.configure(text={"first": "Which setup do you want on both devices?",
                                      "both": "Both devices changed. Which setup do you want?",
                                      "small": "This device's setup got a lot smaller. Keep it?"}[q["why"]] + many)
            here = q["here"]
            sync_box["sides"] = (o, here)
            empty = "   (looks nearly empty)"
            lines = ["%s:  %s%s" % ("The old one" if small else o["device"], cf_sync.about(o),
                                    empty if cf_sync.nearly_empty(o, here) else "")]
            if here:
                lines.append("This device:  %s%s" % (cf_sync.about(here), empty if cf_sync.nearly_empty(here, o) else ""))
            lines.append("The one you don't pick is kept: you can put it back under Earlier setups.")
            ask_text.configure(text="\n".join(lines))
            weak = cf_sync.nearly_empty(o, here)  # (the blue button is never the nearly empty one)
            ask_other.configure(style="Ghost.TButton" if weak else "Accent.TButton")
            ask_this.configure(style="Accent.TButton" if weak else "Ghost.TButton")
            ask_other.configure(text="Bring back the old one" if small else "Use the one from %s" % o["device"])
            ask_this.configure(text="Keep this one" if small else "Use this device's")
            ask_this.state(["!disabled" if q["here"] else "disabled"])
            sync_paint("Waiting for your answer", C["gold"])
            key = (a, q["why"], o["id"])
            if sync_box["shown"] != key:
                sync_box["shown"] = key
                show_page("sync")  # (WoW is closed here: the question may come up in front)
                root.deiconify()
                root.lift()
        elif "old" in kinds or (did and did[0] == "old"):
            d = did[1] if did and did[0] == "old" else next(d for k, d in res.values() if k == "old")
            sync_paint("Update Controller Forever here first: %s has %s, this device %s" % (d["device"], d["cf"], d["mine"]), C["gold"])
        elif "error" in kinds:
            sync_paint(next(d for k, d in res.values() if k == "error"), C["red"])
        elif "playing" in kinds:
            sync_paint("WoW is open: your setup is saved when you log out or close it", C["blue"])
        elif "waiting" in kinds:
            sync_paint("A setup is still downloading. Wait for it before you open WoW", C["gold"])
        elif heads:
            h = max(heads, key=lambda h: h["time"])
            if others:
                sync_paint("WoW is open on %s: changes there may not be here yet" % others[0]["device"], C["gold"])
                return
            if not syncer.state.get("met"):
                sync_paint("Saved. Now pick the same folder on your other device", C["grn"])
                return
            sync_paint(sync_box["last"] or "In sync: from %s, %s" % (h["device"], cf_sync.when(h["time"])), C["grn"])
        else:
            sync_paint("No Controller Forever setup here yet. Log in with the addon once", C["gold"])

    def sync_say(what, d):
        text = ("A newer setup from %s just came in. Close WoW to get it" if what == "late" else
                "WoW is still open on %s. Changes made there may not be here yet") % d["device"]
        core.note("sync: " + text)
        status_var.set(text)
        strip.show(text, 8)

    globals_box["sync"], globals_box["sync_say"] = sync_result, sync_say

    # ================= APP =================
    import cf_tray
    pa = make_page("app", "App", "\uE713")
    b = group(pa, "Windows")
    frozen = bool(cf_tray.own_exe())
    autostart_var = tk.BooleanVar(value=cf_tray.starts_with_windows())
    traymode_var = tk.BooleanVar(value=config.get("close_to_tray", False))

    def app_changed():
        config["close_to_tray"] = bool(traymode_var.get())
        if frozen:
            try:
                cf_tray.start_with_windows(bool(autostart_var.get()))
            except Exception as err:
                status_var.set("Couldn't change Start with Windows: %s" % err)
        elif autostart_var.get():
            autostart_var.set(False)
            status_var.set("Start with Windows works in the downloaded app (CFButtonsAndVoice.exe).")
        save()

    wowopen_var = tk.BooleanVar(value=config.get("open_with_wow", False))

    def wowopen_changed():
        config["open_with_wow"] = bool(wowopen_var.get())
        if config["open_with_wow"] and frozen and not autostart_var.get():
            autostart_var.set(True)  # (it has to be running to see WoW start)
        app_changed()
        status_var.set("Open with WoW: %s." % ("On - it waits in the tray and wakes up when WoW runs"
                                                if config["open_with_wow"] else "Off - always awake"))
        wow_tick(force=True)

    cf_ui.toggle_row(b, C, art, "Open with WoW", wowopen_var, wowopen_changed,
                     "Starts with Windows in the tray and sleeps (mic, buttons and virtual controller off) "
                     "until WoW is running. Wakes up when the game opens, sleeps again when it closes.")
    cf_ui.toggle_row(b, C, art, "Start with Windows", autostart_var, app_changed, "Opens hidden in the tray when you sign in")
    cf_ui.toggle_row(b, C, art, "Close to the tray", traymode_var, app_changed,
                     "The X hides the window and it keeps working. Quit from the tray icon.")

    import cf_return
    _, right = cf_ui.row(b, C, "Controller brings WoW back", "Push a stick or press a button while another window is in "
                         "front, and WoW comes back. Talk buttons and back buttons don't count, so you can still talk into Discord.")
    return_box = ttk.Combobox(right, values=[t for _, t in cf_return.MODES], state="readonly", width=24)
    return_box.set(dict(cf_return.MODES)[config.get("pad_to_wow", "off")])
    return_box.pack(side="right")

    def return_changed(*_):
        config["pad_to_wow"] = {t: k for k, t in cf_return.MODES}[return_box.get()]
        save()

    return_box.bind("<<ComboboxSelected>>", return_changed)

    def check_now():
        status_var.set("Looking for a newer version...")
        upd_wake.set()

    b = group(pa, "Updates")
    _, right = cf_ui.row(b, C, "Version %s" % VERSION, "Looks for a new one every hour. When there is one, a bar with an Update button shows at the top")
    ttk.Button(right, style="Ghost.TButton", text="Check now", command=check_now).pack(side="right")
    label(pa, "Keep the app open while you play: minimised or in the tray is fine.", fg=C["dim"],
          font=("Segoe UI", 9)).pack(anchor="w", padx=28, pady=(12, 0))
    tk.Frame(pa, bg=C["bg"], height=int(18 * S)).pack(fill="x")
    sync_paint()
    watch.start()

    wow_box = {"awake": None}

    def wow_tick(force=False):
        """(Open with WoW) every 2 s: sleep without the game, wake with it."""
        awake = not config.get("open_with_wow") or cf_wowwatch.wow_running()
        was, wow_box["awake"] = wow_box["awake"], awake
        if awake == was:
            return
        pads.asleep = not awake
        if not awake:
            pads.cancel_listening()
        if awake:
            if was is None:
                return  # (starting awake: the mic and virtual controller start as usual)
            core.note("awake: %s" % ("WoW is running" if config.get("open_with_wow") else "Open with WoW off"))
            if config.get("talk_always"):
                voice.set_always(True, config.get("talk_mic"))
            if config.get("virtual_pad") and not mirror.on():
                root.after(1500, lambda: None if pads.asleep or mirror.on() else vpad_start())
            engine_var.set(globals_box.get("engine_text") or "Speech engine: ready")
            globals_box["engine_dot"].configure(fg=C["grn"])
            if config.get("open_with_wow") and root.state() == "withdrawn":
                root.iconify()  # (owner: opens with WoW - on the taskbar, minimised, never over the game)
        else:
            core.note("asleep: waiting for WoW")
            voice.set_always(False)
            if mirror.on():
                vpad_stop()
            engine_var.set("Asleep: waiting for WoW to start")
            globals_box["engine_dot"].configure(fg=C["dim"])
            if config.get("open_with_wow") and was is not None and tray_box.get("tray"):
                root.withdraw()  # (owner: "I closed wow and it stayed open" - closes with WoW, into the tray)

    globals_box["wow_tick"] = wow_tick

    def show_back(_show=True):
        show_page("back")

    def refresh():
        """Each back button as one row: its chip (lights while held), what it does, where it comes from."""
        cf_ui.clear(back_box)
        chip_box["w"] = {}
        if not config["buttons"] and not config.get("chords"):
            label(back_box, "None yet. Press Set Up Paddles, then each paddle in turn.", fg=C["dim"]).pack(
                anchor="w", padx=14, pady=10)
        rows = [("b", i, b_) for i, b_ in enumerate(config["buttons"])] + \
               [("c", i, c) for i, c in enumerate(config.get("chords", []))]
        for kind, i, e in rows:
            f, right = cf_ui.row(back_box, C, "")
            ch = chip(f.line, e["name"])
            ch.configure(width=4)
            ch.pack(side="left", before=f.title)
            f.title.pack_configure(padx=(10, 0))
            if kind == "b":
                chip_box["w"][e["name"]] = ch
                if e.get("acts"):
                    does = "acts as " + cf_mirror.ACT_LABEL[e["acts"]]
                else:
                    does = ("sends " + e["key"]) if e.get("key") else "pick what it acts as"
                extra = ["hold \u2192 %s" % e["long_name"]] if e.get("long_name") else []
                extra += ["double \u2192 %s" % e["double_name"]] if e.get("double_name") else []
                extra += ["toggle"] if e.get("toggle") else []
                src = ("%s key" % core.key_name(e["button"])) if e.get("guid") == core.KEYBOARD else \
                      "button %d  \u00b7  %s" % (e["button"] + 1, e["device"])
            else:
                does = "%s together \u2192 sends %s" % (" + ".join(e.get("labels", [])), e["key"])
                extra, src = [], e.get("device", "")
            f.title.configure(text=does, fg=C["ink"] if (e.get("acts") or e.get("key")) else C["gold"])
            if extra:
                label(f.line, "  \u00b7  ".join(extra), fg=C["blue"], font=("Segoe UI", 9)).pack(side="left", padx=(10, 0))
            label(f.left, src, fg=C["dim"], font=("Segoe UI", 9)).pack(anchor="w", padx=(int(48 * S), 0))
            cf_ui.icon_button(right, "\uE711", lambda k=kind, i=i: remove(k, i), C, C["red"], "Remove").pack(side="right")
            if kind == "b":
                cf_ui.icon_button(right, "\uE70F", lambda i=i: edit_button(config["buttons"][i]), C, None,
                                  "Edit: what it acts as, long / double press, toggle").pack(side="right")
                for w in (f, f.left, f.line, f.title):
                    w.bind("<Double-1>", lambda _e, i=i: edit_button(config["buttons"][i]))
        paint_chips()
        on = config.get("enabled", True)
        on_var.set("On" if on else "Off")
        if bool(en_var.get()) != bool(on):
            en_var.set(on)

    def save():
        core.save_config(config)
        pads.set_config(config)
        refresh()
        if "talk_label" in globals_box:
            globals_box["talk_label"]()

    def edit_button(entry, label_=None):
        """One back button: its slot, toggle, and long / double press (each a slot of its own)."""
        win = tk.Toplevel(root)
        win.title("Back button")
        win.configure(bg=C["bg"])
        win.transient(root)
        win.grab_set()
        lbl = lambda r, t: tk.Label(win, text=t, fg=C["ink"], bg=C["bg"]).grid(row=r, column=0, sticky="w", **pad)
        tk.Label(win, text="%s on %s" % (label_ or (core.key_name(entry["button"]) if entry.get("guid") == core.KEYBOARD
                                             else "Button %d" % (entry["button"] + 1)), entry["device"]),
                 fg=C["mut"], bg=C["bg"]).grid(row=0, column=0, columnspan=2, sticky="w", **pad)
        lbl(1, "Back button:")
        mine = [entry.get("name"), entry.get("long_name"), entry.get("double_name")]
        slots = cf_binds.free_slots(config, keep=mine)
        name_box = ttk.Combobox(win, values=slots, width=10, state="readonly")
        name_box.set(entry.get("name") or (slots[0] if slots else "L4"))
        name_box.grid(row=1, column=1, sticky="w", **pad)
        import cf_mirror
        lbl(2, "Acts as:")
        acts_b = ttk.Combobox(win, values=[lab for _, lab, _ in cf_mirror.ACTS], width=14, state="readonly")
        acts_b.set(cf_mirror.ACT_LABEL.get(entry.get("acts", ""), "Its own key"))
        acts_b.grid(row=2, column=1, sticky="w", **pad)
        lbl(3, "Long press:")
        long_b = ttk.Combobox(win, values=["Off"] + slots, width=10, state="readonly")
        long_b.set(entry.get("long_name") or "Off")
        long_b.grid(row=3, column=1, sticky="w", **pad)
        lbl(4, "Double press:")
        dbl_b = ttk.Combobox(win, values=["Off"] + slots, width=10, state="readonly")
        dbl_b.set(entry.get("double_name") or "Off")
        dbl_b.grid(row=4, column=1, sticky="w", **pad)
        tog = tk.BooleanVar(value=bool(entry.get("toggle")))
        ttk.Checkbutton(win, text="Toggle: press once to hold it down, again to let go", variable=tog).grid(
            row=5, column=0, columnspan=2, sticky="w", **pad)
        tk.Label(win, fg=C["dim"], bg=C["bg"], wraplength=340, justify="left", font=("Segoe UI", 9),
                 text="Acts as holds those controller buttons while you hold this one (Virtual Controller "
                      "turns on). Toggle only works without long / double press.").grid(
            row=6, column=0, columnspan=2, sticky="w", **pad)
        msg = tk.Label(win, fg=C["red"], bg=C["bg"])
        msg.grid(row=7, column=0, columnspan=2, sticky="w", **pad)

        def ok():
            picks = [name_box.get(), long_b.get(), dbl_b.get()]
            real = [p for p in picks if p and p != "Off"]
            if len(real) != len(set(real)):
                msg.configure(text="Pick a different slot for each one.")
                return
            new = entry not in config["buttons"]
            acts_pick = {lab: k for k, lab, _ in cf_mirror.ACTS}.get(acts_b.get(), "")
            if entry.get("guid") == core.KEYBOARD:
                # (a key from iCUE / a keyboard: it can only act as controller buttons)
                if not acts_pick:
                    msg.configure(text="A key back button acts as LT / RT / LT + LB...: pick one in Acts as.")
                    return
                if new:
                    config["buttons"].append({"guid": core.KEYBOARD, "device": "Keyboard", "button": entry["button"],
                                              "key": None, "name": name_box.get(), "acts": acts_pick})
                else:
                    entry["name"], entry["acts"] = name_box.get(), acts_pick
                save()
                win.destroy()
                status_var.set("Saved: %s acts as %s on the virtual controller." % (
                    core.key_name(entry["button"]), cf_mirror.ACT_LABEL[acts_pick]))
                turn_on_vpad()
                return
            if new:
                key = cf_binds.free_key(config)
                if not key:
                    msg.configure(text="All 12 keys (F13 - F24) are in use. Remove one first.")
                    return
                core.add_button(config, entry["guid"], entry["device"], entry["button"], key, name_box.get())
                target = config["buttons"][-1]
            else:
                target = entry
                target["name"] = name_box.get()
            acts = {lab: k for k, lab, _ in cf_mirror.ACTS}.get(acts_b.get(), "")
            if acts:
                target["acts"] = acts
                root.after(100, turn_on_vpad)
            else:
                target.pop("acts", None)
            target["toggle"] = bool(tog.get()) and long_b.get() == "Off" and dbl_b.get() == "Off"
            if not target["toggle"]:
                target.pop("toggle", None)
            for what, box in (("long", long_b), ("double", dbl_b)):
                if not cf_binds.set_extra(config, target, what, box.get()):
                    msg.configure(text="All 12 keys (F13 - F24) are in use. Remove one first.")
                    save()
                    return
            save()
            win.destroy()
            extra = [target.get(w + "_name") for w in ("long", "double") if target.get(w + "_name")]
            status_var.set("Saved. In WoW: Controller Forever > Back Buttons > set up %s%s, pressing it the same way."
                           % (target["name"], (" and " + " / ".join(extra)) if extra else ""))

        ttk.Button(win, text="Save", style="Accent.TButton", command=ok).grid(row=8, column=0, **pad)
        ttk.Button(win, text="Cancel", command=win.destroy).grid(row=8, column=1, **pad)

    def pick_key_and_name(guid, device, button, label_):
        for b_ in config["buttons"]:
            if b_["guid"] == guid and b_["button"] == button:
                return edit_button(b_, label_)
        edit_button({"guid": guid, "device": device, "button": button,
                     "name": "Xbox" if label_.startswith("Xbox") else core.next_free_name(config)}, label_)

    wiz = {"left": [], "seen": set()}

    def wizard_learned(guid, device, button, kind, label_):
        """Set Up Paddles: each press takes the next name; the same button twice is skipped."""
        if kind == "regular":
            status_var.set("That came in as %s - a normal button, or your controller copies it on that paddle "
                           "(then try its other modes, or Steam Input). Press the paddle for %s." % (label_, wiz["left"][0]))
            pads.learning = "wizard"
            learn_box["deadline"] = time.time() + 15
            return
        elif (guid, button) in wiz["seen"]:
            status_var.set("That paddle is set up already. Press another one.")
            return wizard_ask()
        elif guid == core.KEYBOARD:
            name = wiz["left"].pop(0)
            config["buttons"].append({"guid": core.KEYBOARD, "device": "Keyboard", "button": button, "key": None,
                                      "name": name, "acts": ""})
            wiz["seen"].add((guid, button))
            save()
        else:
            key = cf_binds.free_key(config)
            if not key:
                wiz["left"] = []
                status_var.set("All 12 keys are in use.")
                return
            name = wiz["left"].pop(0)
            core.add_button(config, guid, device, button, key, name)
            wiz["seen"].add((guid, button))
            save()
        wizard_ask()

    def wizard_ask():
        if not wiz["left"]:
            pads.learning = False
            keys = [b_["name"] for b_ in config["buttons"] if b_.get("guid") == core.KEYBOARD and not b_.get("acts")]
            status_var.set(("Paddles done. %s came in as keys (iCUE): click the pencil on each and pick what it "
                            "acts as." % ", ".join(keys)) if keys else
                           "Paddles done. In WoW: Controller Forever > Back Buttons, set up L4, R4, L5, R5.")
            return
        pads.learning = "wizard"
        learn_box["deadline"] = time.time() + 15
        status_var.set("Press the paddle for %s... (15 s, wait to stop)" % wiz["left"][0])

    def wizard():
        if not pads.devices:
            messagebox.showinfo(APP_NAME, "No controller found. Plug it in (or connect it) and try again.")
            return
        wiz["left"] = cf_binds.wizard_next(config)
        wiz["seen"] = {(b_["guid"], b_["button"]) for b_ in config["buttons"]}
        if not wiz["left"]:
            status_var.set("L4, R4, L5 and R5 are all set up already. Edit or remove one to change it.")
            return
        show_back(True)
        wizard_ask()

    chord_box = {"first": None}

    def chord_learned(guid, device, button, kind, label_):
        e = cf_binds.match_entry(config["buttons"], guid, device, button)
        if not e:
            pads.learning = False
            status_var.set("Two together works with back buttons you've added here. Add that one first.")
            return
        if chord_box["first"] is None:
            chord_box["first"] = (guid, device, button, e["name"])
            pads.learning = "chord"
            learn_box["deadline"] = time.time() + 10
            status_var.set("Now press the second back button (%s + ...)." % e["name"])
            return
        g1, d1, b1, n1 = chord_box["first"]
        chord_box["first"] = None
        if b1 == button:
            status_var.set("That's the same back button. Press + Two Together again.")
            return
        slots = cf_binds.free_slots(config)
        if not slots or not cf_binds.free_key(config):
            status_var.set("No free slot or key left. Remove one first.")
            return
        win = tk.Toplevel(root)
        win.title("Two together")
        win.configure(bg=C["bg"])
        win.transient(root)
        win.grab_set()
        tk.Label(win, text="%s + %s pressed together is:" % (n1, e["name"]), fg=C["ink"], bg=C["bg"]).grid(
            row=0, column=0, sticky="w", **pad)
        sb = ttk.Combobox(win, values=slots, width=10, state="readonly")
        sb.set(slots[0])
        sb.grid(row=0, column=1, **pad)

        def ok():
            c = cf_binds.add_chord(config, guid, device, [b1, button], [n1, e["name"]], sb.get())
            save()
            win.destroy()
            status_var.set("Saved: %s + %s sends %s. In WoW: Controller Forever > Back Buttons > set up %s, "
                           "pressing both together." % (n1, e["name"], c["key"], c["name"]))

        ttk.Button(win, text="Save", style="Accent.TButton", command=ok).grid(row=1, column=0, **pad)
        ttk.Button(win, text="Cancel", command=win.destroy).grid(row=1, column=1, **pad)

    def add_chord():
        if not config["buttons"]:
            status_var.set("Add two back buttons first.")
            return
        chord_box["first"] = None
        pads.learning = "chord"
        learn_box["deadline"] = time.time() + 10
        show_back(True)
        status_var.set("Press the first of the two back buttons (10 seconds)...")

    globals_box["wizard_learned"] = wizard_learned
    globals_box["chord_learned"] = chord_learned

    def add():
        if not pads.devices:
            messagebox.showinfo(APP_NAME, "No controller found. Plug it in (or connect it) and try again.")
            return
        pads.learning = "button"
        learn_box["deadline"] = time.time() + 10
        status_var.set("Press the back button now (10 seconds)...")
        show_back(True)

    def remove(kind, i):
        if kind == "c":
            cf_binds.remove_chord(config, i)
        else:
            b_ = config["buttons"][i]
            core.remove_button(config, b_["guid"], b_["button"])
        save()

    def toggle():
        config["enabled"] = bool(en_var.get())
        save()

    ttk.Button(bar, style="Accent.TButton", text="Set Up Paddles", command=wizard).pack(side="left")
    ab = ttk.Button(bar, style="Ghost.TButton", text="+ Add One", command=add)
    ab.pack(side="left", padx=6)
    cf_ui.tip(ab, "Add a single back button: press it when asked", C)
    tb = ttk.Button(bar, style="Ghost.TButton", text="+ Two Together", command=add_chord)
    tb.pack(side="left")
    cf_ui.tip(tb, "Two back buttons pressed together send a key of their own (Steam Input chords)", C)

    voice = cf_voice.Voice(lambda text: pads.out.put(("engine", text)),
                           lambda text, took: pads.out.put(("heard", ('Heard: "%s"  (%.2f s)' % (text, took))
                                                            if text else "Heard nothing.")))
    pads.voice = voice
    link.start()
    voice.set_words(config.get("wow_words", True), config.get("custom_words", []))
    voice.set_language(config.get("talk_language", "en"), config.get("talk_translate"))
    voice.load(core.engine_to_load(config))
    if config.get("talk_always") and not (config.get("open_with_wow") and not cf_wowwatch.wow_running()):
        voice.set_always(True, config.get("talk_mic"))
    talk_label()
    globals_box["talk_label"] = talk_label

    tick = {}

    def poll():
        if pads.learning == "talk" and time.time() > learn_box["deadline"]:
            pads.learning = False
            status_var.set("Nothing came in.")
            talk_missed(True)
        elif pads.learning and time.time() > learn_box["deadline"]:
            pads.learning = False
            status_var.set("Nothing came in. Your controller may not send that paddle to Windows: try its other "
                           "mode (XInput / DInput / Switch) or its own app (iCUE...).")
        try:
            while True:
                msg = pads.out.get_nowait()
                if msg[0] == "devices":
                    devices_var.set(("Controllers: " + ", ".join(n for n, _, c in msg[1])) if msg[1]
                                    else "No controller found: plug one in")
                elif msg[0] == "learned" and msg[6] == "talk":
                    _, guid, device, button, kind, label, _, mods = msg
                    status_var.set("")
                    pick_channel(guid, device, button, label, kind, mods)
                elif msg[0] == "talk":
                    heard_var.set(msg[1])
                    strip.show(msg[1], msg[2] if len(msg) > 2 else 30)
                elif msg[0] == "overlay":
                    strip.show(msg[1], 2.5)
                elif msg[0] == "phone":
                    globals_box["phone"]()
                elif msg[0] == "heard":
                    heard_var.set(msg[1])
                elif msg[0] == "learned" and msg[6] == "wizard":
                    globals_box["wizard_learned"](msg[1], msg[2], msg[3], msg[4], msg[5])
                elif msg[0] == "learned" and msg[6] == "chord":
                    globals_box["chord_learned"](msg[1], msg[2], msg[3], msg[4], msg[5])
                elif msg[0] == "learned" and msg[6] == "gyro":
                    globals_box["gyro_learned"](msg[1], msg[2], msg[3], msg[4], msg[5])
                elif msg[0] in ("sync", "sync_say"):
                    globals_box[msg[0]](*msg[1:])
                elif msg[0] == "held":
                    globals_box["chip_held"](msg[1], msg[2], msg[3], msg[4])
                elif msg[0] == "learned":
                    _, guid, device, button, kind, label, _, _ = msg
                    if kind == "regular":
                        status_var.set("That came in as %s: your controller copies %s on that paddle. Try its other "
                                       "mode (XInput / DInput / Switch) or its own app." % (label, label))
                    else:
                        status_var.set("")
                        pick_key_and_name(guid, device, button, label)
                elif msg[0] == "press":
                    _, device, label, key = msg
                    if device:
                        press_var.set("Last press: %s on %s%s" % (label, device, (" -> " + key) if key else ""))
                    elif key:
                        press_var.set("Sent %s (long / double press)" % key)
                elif msg[0] == "engine":
                    globals_box["engine_text"] = msg[1]
                    if pads.asleep:
                        continue
                    engine_var.set(msg[1])
                    low = msg[1].lower()
                    globals_box["engine_dot"].configure(fg=C["grn"] if "ready" in low else
                                                        C["red"] if ("didn't" in low or "couldn't" in low) else C["gold"])
                elif msg[0] == "error":
                    status_var.set(msg[1])
        except queue.Empty:
            pass
        if (status_var.get() and not pads.learning and not inst["busy"] and time.time() - stat_t["t"] > 14):
            status_var.set("")  # (3.11 revamp: a message stays 14 s, then the line goes away)
        strip.tick()
        tick["n"] = tick.get("n", 0) + 1
        if tick["n"] % 5 == 0:
            globals_box["phone_tick"]()
        if tick["n"] % 40 == 1 and "gyro" in globals_box:  # (every 2 s: gyro status + battery)
            g = globals_box["gyro"]
            gyro_status.set(g.status)
            bat, low = [], []
            if g.battery:
                bat.append("%s %d%%%s" % (g.battery[0], g.battery[1], " (charging)" if g.battery[2] else ""))
                if g.battery[1] <= 15 and not g.battery[2]:
                    low.append(bat[-1])
            for slot, pct, wired in cf_gyro.xbox_battery():
                if pct is not None:
                    bat.append("Xbox pad %d%%" % pct)
                    if pct <= 15:
                        low.append(bat[-1])
            battery_var.set(("Battery: " + ", ".join(bat)) if bat else "")
            if low and not globals_box.get("low_told"):
                globals_box["low_told"] = True
                status_var.set("Controller battery low: " + ", ".join(low))
        if tick["n"] % 60 == 30 and "rehide" in globals_box:
            globals_box["rehide"]()
        if tick["n"] % 40 == 5:  # (every 2 s: Open with WoW)
            globals_box["wow_tick"]()
        if tick["n"] % 100 == 0:  # (every 5 s: a stuck engine load is retried)
            voice.ensure_loaded(core.engine_to_load(config))
        root.after(50, poll)

    def closing():
        try:
            voice.set_always(False)
        except Exception:
            pass
        watch.stopping = True
        link.stop()
        pads.stopping = True
        pads.join(timeout=1)
        pads.hush.close()  # (again, in case the thread was busy: nobody stays muted)
        if "vpad_stop" in globals_box and config.get("virtual_pad"):
            globals_box["vpad_stop"]()
        if "gyro" in globals_box:
            globals_box["gyro"].stopping = True
        if tray_box.get("tray"):
            tray_box["tray"].stop()
        root.destroy()

    # (3.11) tray icon: click = show, right click = Show / Quit; the X hides when Close to the tray is on
    tray_box = {"q": queue.Queue()}
    if sys.platform == "win32":
        try:
            tray_box["tray"] = cf_tray.Tray("%s %s" % (APP_NAME, VERSION), lambda: tray_box["q"].put("show"),
                                            lambda: tray_box["q"].put("quit"))
            tray_box["tray"].start()
        except Exception as err:
            core.note("tray icon failed: %s" % err)

    def x_pressed():
        if config.get("close_to_tray") and tray_box.get("tray"):
            strip.stop_move()
            root.withdraw()
        else:
            closing()

    def tray_poll():
        try:
            while True:
                what = tray_box["q"].get_nowait()
                if what == "show":
                    root.deiconify()
                    root.lift()
                    root.focus_force()
                elif what == "quit":
                    closing()
                    return
        except queue.Empty:
            pass
        root.after(200, tray_poll)

    root.protocol("WM_DELETE_WINDOW", x_pressed)
    tray_poll()
    if "--tray" in sys.argv and tray_box.get("tray"):
        root.withdraw()  # (started with Windows: hidden in the tray)
    refresh()
    poll()
    # (the window opens as tall as the page, up to most of the screen)
    root.update_idletasks()
    show_page(config.get("ui_page") if config.get("ui_page") in pages else "voice")
    root.geometry("%dx%d" % (min(int(840 * S), int(root.winfo_screenwidth() * 0.9)),
                             min(int(640 * S), int(root.winfo_screenheight() * 0.85))))
    root.mainloop()


def self_test(sample, out_path):
    """--selftest sample.wav out.txt: the speech engine on a sample, the
    result written to out.txt. No window, no microphone, no keys."""
    import wave
    import numpy as np
    import cf_voice
    lines = []
    try:
        w = wave.open(sample)
        audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        heard = []
        v = cf_voice.Voice(lines.append, lambda text, took: heard.append((text, took)))
        v.load(sys.argv[sys.argv.index("--selftest") + 3] if len(sys.argv) > sys.argv.index("--selftest") + 3 else "tiny.en")
        for _ in range(1200):
            if v.model is not None or not v.loading:
                break
            time.sleep(0.1)

        class Done:
            def stop(self): pass
            def close(self): pass

        v.stream, v.chunks, v.started, v.held = Done(), [audio], time.time() - 5, True
        v.stop(lambda text: None)
        for _ in range(200):
            if heard:
                break
            time.sleep(0.05)
        lines.append("heard %r in %.2f s" % heard[0] if heard else "heard nothing")
        lines.append("microphones: %s" % ", ".join(n for _, n in cf_voice.microphones()))
    except Exception as err:
        lines.append("FAILED: %r" % (err,))
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(chr(10).join(lines))


def raw_scan(argv):
    """--rawscan [seconds] [out.txt]: the controller's raw HID reports,
    every change printed (and written to the file), sends nothing."""
    import cf_hid
    seconds = 15
    out_path = None
    for a in argv:
        if a.isdigit():
            seconds = int(a)
        elif a.lower().endswith(".txt"):
            out_path = a
    lines = []

    def say(text):
        print(text)
        lines.append(text)

    try:
        cf_hid.scan(seconds, say)
    except Exception as err:
        say("FAILED: %r" % (err,))
    if out_path:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(chr(10).join(lines))


if __name__ == "__main__":
    if "--release-key" in sys.argv:  # (3.13: cf_hush's guard, after a crash)
        import cf_hush
        cf_hush.release_key(sys.argv[sys.argv.index("--release-key") + 1])
    elif "--rawscan" in sys.argv:
        raw_scan(sys.argv[sys.argv.index("--rawscan") + 1:])
    elif "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        self_test(sys.argv[i + 1], sys.argv[i + 2])
    elif "--list" in sys.argv:
        list_controllers()
    else:
        if "--wait-pid" in sys.argv:  # (3.11: started by an update; the old copy is closing)
            import cf_update
            cf_update.wait_for(int(sys.argv[sys.argv.index("--wait-pid") + 1]))
        try:
            import cf_update
            cf_update.tidy()
        except Exception:
            pass
        main_window()
