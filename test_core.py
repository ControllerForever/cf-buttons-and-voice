import json
import sys
"""Offline tests for CF Back Buttons (no controller, no keys sent)."""
import os
import tempfile
import unittest

import cf_backbuttons_core as core


class Core(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_clipboard_calls_take_64_bit_addresses(self):
        """(10-20 log: heard 'Test, can you hear me?', then nothing - the paste
        died) GlobalAlloc / GlobalLock answer with 64-bit addresses: Python
        cut them to 32 bits, so on some PCs the paste crashed. Nothing pressed."""
        import ctypes
        send = core.windows_sender()
        k = send.kernel32
        self.assertEqual(k.GlobalAlloc.restype, ctypes.c_void_p)
        self.assertEqual(k.GlobalLock.restype, ctypes.c_void_p)
        self.assertEqual(send.user32.SetClipboardData.argtypes[1], ctypes.c_void_p)

    def test_f_keys_can_be_talk_buttons(self):
        """(10-20, user: paddles sent as F keys by iCUE weren't seen as talk
        buttons) F1 - F24 are talk buttons too: kept as the "keyboard" device."""
        self.assertEqual(core.F_KEYS[0x70], "F1")
        self.assertEqual(core.F_KEYS[0x87], "F24")
        self.assertEqual(len(core.F_KEYS), 24)
        config = {"buttons": [], "talks": []}
        core.set_talk(config, core.KEYBOARD, "Keyboard", 0x83, "F20", "say")
        self.assertEqual(core.is_talk(config, core.KEYBOARD, 0x83)["channel"], "say")
        self.assertEqual(core.keyboard_talk_keys(config), [0x83])
        downs, ups = core.key_changes({0x83}, {0x84})
        self.assertEqual((downs, ups), ([0x84], [0x83]))
        import tempfile, json
        path = os.path.join(tempfile.mkdtemp(), "c.json")
        json.dump(config, open(path, "w"))
        back = core.load_config(path)
        self.assertEqual(core.is_talk(back, core.KEYBOARD, 0x83)["label"], "F20", "kept on reload")

    def test_any_key_can_talk(self):
        """(12-16, Italian in #cf-voice: wanted a numpad key, the app only took
        F keys) any keyboard key or mouse side button can be a talk button;
        keys that type are held back from the game, F keys aren't."""
        self.assertEqual(core.key_name(0x65), "Numpad 5")
        self.assertEqual(core.key_name(0x05), "Mouse 4")
        self.assertNotIn(0x01, core.TALK_KEYS, "left mouse never")
        self.assertNotIn(0x1B, core.TALK_KEYS, "Escape never")
        self.assertTrue(core.key_is_swallowed(0x65))
        self.assertFalse(core.key_is_swallowed(0x74), "F5 may be a CF back button")
        self.assertFalse(core.key_is_swallowed(0x05))
        self.assertTrue(core.key_is_spare(0x7C) and core.key_is_spare(0x06) and not core.key_is_spare(0x41))
        config = {"buttons": [], "talks": []}
        core.set_talk(config, core.KEYBOARD, "Keyboard", 0x65, "Numpad 5", "party")
        self.assertEqual(core.keyboard_talk_keys(config), [0x65])

    def test_talk_log(self):
        """(10-20: a player's talk button heard them but typed nothing, even in
        Notepad) every talk step goes in a log file to send back."""
        import tempfile
        path = os.path.join(tempfile.mkdtemp(), "talk_log.txt")
        os.environ["CF_TALK_LOG"] = path
        try:
            for i in range(core.TALK_LOG_LINES + 50):
                core.note("step %d" % i)
            lines = open(path, encoding="utf-8").read().splitlines()
            self.assertEqual(len(lines), core.TALK_LOG_LINES, "kept short")
            self.assertTrue(lines[-1].endswith("step %d" % (core.TALK_LOG_LINES + 49)), "newest last")
            self.assertEqual(core.talk_log_path(), path, "where it is")
        finally:
            del os.environ["CF_TALK_LOG"]

    def test_keys(self):
        self.assertEqual(core.KEY_ORDER, ["F%d" % n for n in range(13, 25)])
        for key in core.KEY_ORDER:
            self.assertIn(key, core.KEYS)
        self.assertEqual(core.KEYS["F13"], (0x7C, 0x64))
        self.assertEqual(core.KEYS["F24"], (0x87, 0x76))

    def test_mapping_and_classify(self):
        by = core.parse_mapping({"a": "b0", "leftshoulder": "b4", "paddle1": "b11", "leftx": "a0", "dpup": "h0.1"})
        self.assertEqual(by, {0: "a", 4: "leftshoulder", 11: "paddle1"})
        self.assertEqual(core.classify(0, by), ("regular", "A"))
        self.assertEqual(core.classify(11, by), ("extra", "Paddle 1"))
        self.assertEqual(core.classify(15, by), ("extra", "Button 16"))
        by = core.parse_mapping({"guide": "b10"})
        self.assertEqual(core.classify(10, by), ("extra", "Xbox / Home button"), "the Xbox button can be mapped (18 Oct)")
        self.assertIn("Xbox", core.BUTTON_NAMES)
        self.assertEqual(core.parse_mapping(None), {})

    def test_config_roundtrip_and_bad_entries(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sub", "config.json")
            self.assertEqual(core.load_config(path)["buttons"], [])
            c = core.load_config(path)
            core.add_button(c, "g1", "Pad", 11, "F13", "L4")
            core.save_config(c, path)
            self.assertEqual(core.load_config(path)["buttons"], c["buttons"])
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"buttons": [{"guid": "g", "button": 1, "key": "A"}, {"guid": "g", "button": "x", "key": "F13"}]}')
            self.assertEqual(core.load_config(path)["buttons"], [], "bad keys / buttons dropped")
            with open(path, "w", encoding="utf-8") as f:
                f.write("not json")
            self.assertEqual(core.load_config(path)["buttons"], [])

    def test_add_moves_and_frees(self):
        c = {"enabled": True, "buttons": []}
        self.assertEqual(core.next_free_key(c), "F13")
        self.assertEqual(core.next_free_name(c), "L4")
        core.add_button(c, "g", "Pad", 11, "F13", "L4")
        self.assertEqual((core.next_free_key(c), core.next_free_name(c)), ("F14", "R4"))
        core.add_button(c, "g", "Pad", 11, "F15", "L4")
        self.assertEqual(len(c["buttons"]), 1, "same button again: changed, not doubled")
        core.add_button(c, "g", "Pad", 12, "F15", "R4")
        self.assertEqual([b["button"] for b in c["buttons"]], [12], "a key belongs to one button")
        core.remove_button(c, "g", 12)
        self.assertEqual(c["buttons"], [])
        with self.assertRaises(ValueError):
            core.add_button(c, "g", "Pad", 1, "A", "L4")

    def test_mapper(self):
        sent = []
        c = {"enabled": True, "buttons": [{"guid": "g", "device": "", "button": 11, "key": "F13", "name": "L4"}]}
        m = core.Mapper(c, lambda key, down: sent.append((key, down)))
        self.assertEqual(m.button("g", 0, True), None, "not a back button: nothing")
        self.assertEqual(m.button("other", 11, True), None, "another controller: nothing")
        self.assertEqual(m.button("g", 11, True), "F13")
        self.assertEqual(m.button("g", 11, True), None, "held: no second press")
        self.assertEqual(m.button("g", 11, False), "F13")
        self.assertEqual(m.button("g", 11, False), None, "not held: nothing to let go")
        self.assertEqual(sent, [("F13", True), ("F13", False)], "one press, one key")
        m.button("g", 11, True)
        m.release_device("g")
        self.assertEqual(sent[-1], ("F13", False), "unplugged while held: let go")
        m.button("g", 11, True)
        m.release_all()
        self.assertEqual(sent[-1], ("F13", False), "closing: let go")
        c["enabled"] = False
        n = len(sent)
        m.button("g", 11, True)
        self.assertEqual(len(sent), n, "switched off: no keys")

    def test_dpad_as_buttons(self):
        self.assertEqual(core.hat_code(0, 1), 1)
        self.assertEqual(core.hat_code(1, 0), 2)
        self.assertEqual(core.hat_code(0, -1), 4)
        self.assertEqual(core.hat_code(-1, 0), 8)
        self.assertEqual(core.hat_code(1, 1), 1, "a diagonal: the vertical")
        self.assertEqual(core.hat_code(0, 0), 0)
        self.assertEqual(core.classify(core.hat_button(4), {}), ("regular", "D-pad Down"), "a direction, named")
        c = {"enabled": True, "buttons": [], "talk": None}
        core.set_talk(c, "g", "Pad", core.hat_button(1), "D-pad Up")
        self.assertTrue(core.is_talk(c, "g", core.hat_button(1)))

    def test_talk_button(self):
        c = {"enabled": True, "buttons": [], "talks": []}
        core.add_button(c, "g", "Pad", 11, "F13", "L4")
        core.set_talk(c, "g", "Pad", 11, "Paddle 1", "party")
        self.assertEqual(core.is_talk(c, "g", 11)["channel"], "party", "a talk button with its channel")
        self.assertEqual(c["buttons"], [], "a back button made the talk button stops being a back button")
        self.assertEqual(core.is_talk(c, "g", 12), None)
        core.set_talk(c, "g", "Pad", 12, "Paddle 2", "raid")
        self.assertEqual(len(c["talks"]), 2, "several talk buttons")
        core.set_talk(c, "g", "Pad", 12, "Paddle 2", "guild")
        self.assertEqual([t["channel"] for t in c["talks"]], ["party", "guild"], "the same button again: changed, not doubled")
        core.add_button(c, "g", "Pad", 11, "F13", "L4")
        self.assertEqual(core.is_talk(c, "g", 11), None, "and the other way round")
        core.remove_talk(c, "g", 12)
        self.assertEqual(c["talks"], [])

    def test_triggers_tell_talk_buttons_apart(self):
        self.assertEqual(core.parse_axes({"lefttrigger": "a4", "righttrigger": "a5", "a": "b0"}), {"lefttrigger": 4, "righttrigger": 5})
        self.assertEqual(core.parse_axes({"lefttrigger": "b6"}), {}, "a trigger that's a button: not an axis")
        self.assertEqual(core.mods_code(False, False), "none")
        self.assertEqual(core.mods_code(True, False), "lt")
        self.assertEqual(core.mods_code(True, True), "ltrt")

        c = {"enabled": True, "buttons": [], "talks": []}
        core.set_talk(c, "g", "Pad", core.hat_button(8), "D-pad Left", "group", "none")
        self.assertEqual(core.is_talk(c, "g", core.hat_button(8), "none")["channel"], "group", "D-pad Left alone: talks")
        self.assertEqual(core.is_talk(c, "g", core.hat_button(8), "lt"), None, "LT + D-pad Left: not this one (10-18)")
        core.set_talk(c, "g", "Pad", core.hat_button(8), "D-pad Left", "party", "lt")
        self.assertEqual(core.is_talk(c, "g", core.hat_button(8), "lt")["label"], "LT + D-pad Left", "...unless set up as LT + D-pad Left")
        self.assertEqual(len(c["talks"]), 2)
        core.remove_talk(c, "g", core.hat_button(8), "lt")
        self.assertEqual([t["mods"] for t in c["talks"]], ["none"])

    def test_route_text(self):
        self.assertEqual(core.route_text("need a heal", "default"), "need a heal", "chat's own channel: as said")
        self.assertEqual(core.route_text("need a heal", "party"), "/p need a heal", "the button's channel in front")
        self.assertEqual(core.route_text("Raid, pull in ten", "party"), "/raid Pull in ten", "the channel said first wins")
        self.assertEqual(core.route_text("guild hello all", "default"), "/g Hello all")
        self.assertEqual(core.route_text("Yell, for the horde", "party"), "/y For the horde", "yell said first")
        self.assertEqual(core.route_text("shout for the horde", "party"), "/y For the horde", "shout: the same")
        self.assertEqual(core.route_text("general anyone selling bags", "party"), "/1 Anyone selling bags", "general: /1")
        self.assertEqual(core.route_text("hi", "general"), "/1 hi", "a General button")
        self.assertEqual(core.route_text("Whisper are you coming", "party"), "/cfw Are you coming", "a whisper: to your target, by the addon")
        self.assertEqual(core.route_text("tell", "party"), None, "a whisper with nothing after: nothing")
        self.assertEqual(core.route_text("group pull in ten", "say"), "/cfchat Pull in ten", "group: the addon picks raid / party / say")
        self.assertEqual(core.route_text("need a heal", "group"), "/cfchat need a heal", "a Group (auto) button")
        self.assertEqual(core.route_text("on my way", "target"), "/cfw on my way", "a Whisper target button")
        self.assertEqual(core.route_text("Cancel.", "party"), None, "cancel: nothing goes in")
        self.assertEqual(core.route_text("never mind", "party"), None)
        self.assertEqual(core.route_text("party", "raid"), None, "a channel word alone: nothing")
        self.assertEqual(core.route_text("", "party"), None)
        self.assertEqual(core.route_text("Party time tonight", "default"), "/p Time tonight", "(a line starting with a channel word goes there)")

    def test_beep_volume(self):
        import cf_voice
        self.assertEqual([core.clean_volume(None, False), core.clean_volume(None, None), core.clean_volume("loud", False), core.clean_volume("x")],
                         ["off", "normal", "loud", "normal"], "the old switch turned off stays off")
        peaks = [abs(cf_voice.tones("start", v)).max() for v in ("quiet", "normal", "loud")]
        self.assertTrue(0 < peaks[0] < peaks[1] < peaks[2] <= 0.31, peaks)

    def test_talk_config(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "c.json")
            c = core.load_config(path)
            self.assertEqual((c["talk_close"], c["talk_close_own"]), (True, False), "close after sending: on to start (3.21)")
            for old, want in (({"talk_close": False}, (True, False)), ({"talk_close": True}, (True, True)),
                              ({"talk_close": False, "talk_close_own": False}, (False, False)), ({"talk_close": True, "talk_close_own": False}, (True, False))):
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(old, f)
                back = core.load_config(path)
                self.assertEqual((back["talk_close"], back["talk_close_own"]), want, "%s: on once, then the player's choice" % old)
            os.remove(path)
            c = core.load_config(path)
            self.assertEqual((c["talks"], c["talk_open_chat"], c["talk_send"], c["talk_model"]), ([], True, False, "tiny.en"),
                             "to start: no talk button, opens chat, doesn't send, fastest")
            self.assertEqual((c["talk_always"], c["talk_volume"], c["talk_overlay"]), (False, "normal", True), "not always listening; cues and words on")
            self.assertEqual(c["talk_toggle"], False, "hold to talk to start")
            self.assertEqual(c["talk_grace"], 2, "two seconds to cancel before a line is sent")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"talk_grace": 99}')
            self.assertEqual(core.load_config(path)["talk_grace"], 2, "a silly wait: the usual one")
            core.set_talk(c, "g", "Pad", 3, "Y", "raid")
            c["talk_send"], c["talk_model"] = True, core.PARAKEET
            core.save_config(c, path)
            back = core.load_config(path)
            self.assertEqual((back["talks"][0]["button"], back["talks"][0]["channel"], back["talk_send"], back["talk_model"]), (3, "raid", True, "parakeet"))
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"talk": {"guid": "g", "button": 7, "label": "X"}, "talk_model": "huge"}')
            back = core.load_config(path)
            self.assertEqual((back["talks"][0]["button"], back["talks"][0]["channel"], back["talk_model"]), (7, "default", "tiny.en"), "the old single talk button kept; bad values dropped")

    def test_words_position(self):
        import cf_strip
        main = (0, 0, 2560, 1440)
        self.assertEqual(cf_strip.place("bottom", (400, 50), None, main), (1080, 1098), "bottom: where it always was")
        self.assertEqual(cf_strip.place("custom", (400, 50), [300, 200], main), (100, 175), "my spot: the strip's middle there")
        self.assertEqual(cf_strip.place("custom", (900, 90), [300, 1430], main), (0, 1350), "a long line stays on the screen")
        self.assertEqual(cf_strip.place("custom", (400, 50), [-1000, -700], (-2560, -1440, 0, 0)), (-1200, -725), "a screen left / above")
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "c.json")
            for saved, spot, xy in (("{}", "bottom", None), ('{"talk_spot": "top"}', "top", None), ('{"talk_spot": "moon"}', "bottom", None),
                                    ('{"talk_spot": "custom"}', "bottom", None), ('{"talk_spot": "custom", "talk_spot_xy": [5, "a"]}', "bottom", None),
                                    ('{"talk_spot": "custom", "talk_spot_xy": [-50, 900]}', "custom", [-50, 900])):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(saved)
                c = core.load_config(path)
                self.assertEqual((c["talk_spot"], c["talk_spot_xy"]), (spot, xy), saved)
            core.save_config(c, path)
            self.assertEqual(core.load_config(path)["talk_spot_xy"], [-50, 900], "kept after a restart")

    def test_clean_text(self):
        self.assertEqual(core.clean_text(" Need a heal  over here. "), "Need a heal over here.")
        self.assertEqual(core.clean_text("[BLANK_AUDIO]"), "")
        self.assertEqual(core.clean_text("(music) inv me"), "inv me")
        self.assertEqual(core.clean_text("a|cffff0000b"), "a cffff0000b", "no colour codes into chat")
        self.assertEqual(core.clean_text("one" + chr(10) + "two"), "one two")
        self.assertEqual(len(core.clean_text("x" * 400)), 255, "chat's limit")
        self.assertEqual(core.clean_text(None), "")
        self.assertEqual(core.clean_text("hey, " + chr(1087) + chr(1088) + chr(1080)), "hey,", "another alphabet: left out (10-18: it showed as ????)")
        self.assertEqual(core.clean_text("don" + chr(8217) + "t"), "don't", "curly quotes made plain")
        self.assertEqual(core.clean_text("caf" + chr(233)), "cafe", "accents dropped to plain letters")


class VoiceBits(unittest.TestCase):
    def test_mic_names_and_rate(self):
        import numpy as np
        import cf_voice
        raw = "Headset (@System32" + chr(92) + "drivers" + chr(92) + "bthhfenum.sys,#2;%1 Hands-Free%0" + chr(10) + ";(WH-1000XM3))"
        self.assertEqual(cf_voice.clean_mic_name(raw), "Headset (WH-1000XM3)")
        self.assertEqual(cf_voice.clean_mic_name("Microphone (Realtek HD Audio Mic input)"), "Microphone (Realtek HD Audio Mic input)")
        self.assertEqual(cf_voice.to_rate(np.zeros(48000, dtype=np.float32), 48000).size, 16000, "48 kHz mic -> 16 kHz")
        self.assertEqual(cf_voice.to_rate(np.zeros(16000, dtype=np.float32), 16000).size, 16000)


class WowWords(unittest.TestCase):
    """(10-24, owner: "implement WORLD OF WARCRAFT language into it") the
    game's words for every engine: Whisper's prompt, and a fix pass after
    any engine (Parakeet too) - plain English left alone."""

    MISHEARD = [
        ("LFG zoo gurub need heals", "LFG Zul'Gurub need heals"),
        ("anyone going to ore grimmar?", "anyone going to Orgrimmar?"),
        ("I'm in el win forest", "I'm in Elwynn Forest"),
        ("im in elwin forest", "im in Elwynn Forest"),
        ("I'm o o m", "I'm OOM"),
        ("O.O.M. need a drink", "OOM need a drink"),
        ("L F G dead mines", "LFG Deadmines"),
        ("L.F.G. Deadmines", "LFG Deadmines"),
        ("lfm molten core", "LFM Molten Core"),
        ("need power word fortitude please", "need Power Word: Fortitude please"),
        ("lfg scholo mance", "LFG Scholomance"),
        ("wts rune cloth pst", "WTS Runecloth PST"),
        ("pull in ten, aoe the pack", "pull in ten, AoE the pack"),
        ("Need a heel over here.", "Need a heal over here."),
        ("heading to storm wind then iron forge", "heading to Stormwind then Ironforge"),
        ("we wiped on rag na ros", "we wiped on Ragnaros"),
        ("who has onyxia's attunement", "who has Onyxia's attunement"),
        ("lf tank for strat home", "lf tank for Stratholme"),
        ("need a c c on that", "need a CC on that"),
        ("b r b", "brb"),
        ("naxramas tonight", "Naxxramas tonight"),
        ("going to silly thus", "going to Silithus"),
        ("un goro crater", "Un'Goro Crater"),
        ("under city", "Undercity"),
        ("cast frost bolt", "cast Frostbolt"),
        ("polly morph the add", "Polymorph the add"),
        ("sunder armour stacks", "Sunder Armor stacks"),
        ("zul farak run", "Zul'Farrak run"),
        ("gnome regan", "Gnomeregan"),
        ("black wing lair", "Blackwing Lair"),
        ("kel thuzad", "Kel'Thuzad"),
        ("c thun", "C'Thun"),
        ("orgrimar", "Orgrimmar"),
        ("darnasus", "Darnassus"),
        ("tauran warrior lfg", "Tauren warrior LFG"),
        ("Agro on me", "Aggro on me"),
        ("out of manna", "out of mana"),
        ("lets go to the barrens", "lets go to the Barrens"),
        ("wailing caverns", "Wailing Caverns"),
        ("Dead mines, anyone?", "Deadmines, anyone?"),
        ("lfg u b r s", "LFG UBRS"),
    ]

    PLAIN = [
        "Need a heal over here, pulling the next pack in 10 seconds.",
        "Pull in 10 seconds, everyone ready?",
        "I am desolate", "the hacker got me", "ragnarok is a movie", "my organism", "dial the number",
        "that was a cheap shot", "can I get mark of the wild", "sheep the add", "brb", "gg wp", "ty np",
        "I will be right back", "on my way", "can you hear me?", "Test, can you hear me?",
        "Is anyone selling bags?", "Thanks for the group, see you tomorrow.", "Sorry, I have to go eat dinner.",
        "The storm is coming and the wind is cold.", "I live under the city bridge.", "Charge in when ready.",
        "Taunt it off me", "renew please", "I need to kick that", "the horde is coming", "a silly thing",
        "What time is it?", "Healing emotion is a thing", "The thunder was blue.", "Earth robots are cool",
        "Shield basic training", "Let me check my bags", "where are you going", "Dad, I'm playing.",
        "I love this game so much", "spell ok", "at yes", "Can you invite me?", "follow me",
        "Party, we're ready", "Whisper are you coming", "Cancel.", "never mind", "Raid, pull in ten",
    ]

    def test_mishearings_fixed(self):
        import wow_vocab
        for heard, want in self.MISHEARD:
            self.assertEqual(wow_vocab.correct(heard), want, heard)

    def test_plain_english_untouched(self):
        import wow_vocab
        for line in self.PLAIN:
            self.assertEqual(wow_vocab.correct(line), line, "changed plain English: %r" % line)

    def test_common_words_alone_untouched(self):
        """Every common English word on its own (Whisper's word list) goes
        through as said, but for a few chat abbreviations and boss names."""
        import wow_vocab, wow_english
        allowed = {"aoe": "AoE", "boe": "BoE", "dps": "DPS", "npc": "NPC", "pst": "PST", "pvp": "PvP", "rfc": "RFC",
                   "garr": "Garr", "herod": "Herod", "hearthstone": "Hearthstone"}
        changed = {}
        for word in sorted(wow_english.WORDS)[::3]:
            out = wow_vocab.correct(word)
            if out != word:
                changed[word] = out
        self.assertEqual({w: o for w, o in changed.items() if allowed.get(w) != o}, {})

    def test_off_switch(self):
        import wow_vocab, cf_voice
        self.assertEqual(wow_vocab.correct("zoo gurub", enabled=False), "zoo gurub")
        self.assertEqual(cf_voice.finish(" zoo gurub ", wow_words=False), "zoo gurub", "off: only cleaned")
        self.assertEqual(cf_voice.finish(" lfg zoo gurub [BLANK_AUDIO]"), "LFG Zul'Gurub", "on: cleaned and fixed")
        prompt, hot = wow_vocab.build_prompt(["Diail"], enabled=False)
        self.assertEqual((prompt, hot), (None, None), "off: the engine's old short hint, as before WoW words")

    def test_custom_words(self):
        import wow_vocab
        mine = wow_vocab.clean_custom("Diail\n  Forever   Guild \n\ndiail\nBad|Name\nThunderhoof\n")
        self.assertEqual(mine, ["Diail", "Forever Guild", "BadName", "Thunderhoof"], "one per line, cleaned, each once")
        self.assertEqual(wow_vocab.correct("diail come here", mine), "Diail come here", "your name, your capitals")
        self.assertEqual(wow_vocab.correct("join forever guild", mine), "join Forever Guild")
        self.assertEqual(wow_vocab.correct("ask thunder hoof", mine), "ask Thunderhoof", "said as two words")
        self.assertEqual(wow_vocab.correct("ask thunderhooff", mine), "ask Thunderhoof", "a near miss of a long one")
        self.assertEqual(wow_vocab.correct("dial the number", mine), "dial the number", "plain English is not your name")
        self.assertEqual(wow_vocab.correct("diail come here"), "diail come here", "not without your words")
        self.assertEqual(len(wow_vocab.clean_custom(["w%d" % i for i in range(500)])), 200, "at most 200")
        # in the prompt: as hotwords, or first in the prompt when hotwords can't be used
        prompt, hot = wow_vocab.build_prompt(mine, hotwords_ok=True)
        self.assertTrue(hot.startswith("Diail, Forever Guild"))
        self.assertNotIn("Diail", prompt)
        prompt, hot = wow_vocab.build_prompt(mine, hotwords_ok=False)
        self.assertIsNone(hot)
        self.assertTrue(prompt.startswith("Diail, Forever Guild"), "your words first")

    def test_custom_words_in_config(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "c.json")
            c = core.load_config(path)
            self.assertEqual((c["wow_words"], c["custom_words"]), (True, []), "to start: WoW words on, no words of your own")
            c["wow_words"], c["custom_words"] = False, ["Diail", "Bob"]
            core.save_config(c, path)
            back = core.load_config(path)
            self.assertEqual((back["wow_words"], back["custom_words"]), (False, ["Diail", "Bob"]))
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"custom_words": "nope", "wow_words": 0}')
            back = core.load_config(path)
            self.assertEqual(back["custom_words"], ["nope"])
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"custom_words": 5}')
            self.assertEqual(core.load_config(path)["custom_words"], [], "a bad value: none")

    def test_prompt_budget(self):
        """Whisper reads at most 223 prompt tokens, and the answer gets what's
        left of 448: the prompt and hotwords stay within PROMPT_TOKENS."""
        import wow_vocab
        many = ["Name%dlongish" % i for i in range(150)]
        for custom in ([], ["Diail"], many):
            for ok in (True, False):
                prompt, hot = wow_vocab.build_prompt(custom, hotwords_ok=ok)
                total = wow_vocab.estimate_tokens(prompt) + wow_vocab.estimate_tokens(hot or "")
                self.assertLessEqual(total, wow_vocab.PROMPT_TOKENS, (custom[:2], ok))
                self.assertIn("Orgrimmar", prompt, "the game's words always get in")
                if hot:
                    self.assertLessEqual(wow_vocab.estimate_tokens(hot), wow_vocab.HOTWORD_TOKENS)
        prompt, _ = wow_vocab.build_prompt([])
        self.assertGreaterEqual(sum(line in prompt for line in wow_vocab.PROMPT_LINES), 3, "the first lines fit, even guessing the count")

    def test_prompt_budget_real_tokenizer(self):
        """The same with Whisper's real tokenizer, when a model is on this PC
        (nothing is downloaded): within budget, and the guess never too low."""
        import glob
        files = glob.glob(os.path.join(os.environ.get("APPDATA", ""), "CFBackButtons", "models", "*", "snapshots", "*", "tokenizer.json"))
        # (the English prompt is for the English models: their tokenizer first)
        files.sort(key=lambda f: 0 if ".en" in f else 1)
        try:
            import tokenizers
        except ImportError:
            files = []
        if not files:
            self.skipTest("no Whisper tokenizer on this PC")
        import wow_vocab
        tok = tokenizers.Tokenizer.from_file(files[0])
        count = lambda text: len(tok.encode(" " + text.strip(), add_special_tokens=False).ids)
        for line in wow_vocab.PROMPT_LINES:
            self.assertGreaterEqual(wow_vocab.estimate_tokens(line), count(line), line)
        for custom in ([], ["Diail", "Forever Guild"], ["Name%dlongish" % i for i in range(150)]):
            prompt, hot = wow_vocab.build_prompt(custom, count=count)
            self.assertLessEqual(count(prompt) + (count(hot) if hot else 0), wow_vocab.PROMPT_TOKENS)
            self.assertLess(count(prompt), 223)
            if not custom:
                self.assertGreaterEqual(sum(line in prompt for line in wow_vocab.PROMPT_LINES), 5, "most lines fit")

    def test_prompt_echo_dropped(self):
        import wow_vocab, cf_voice
        prompt, hot = wow_vocab.build_prompt(["Diail"])
        echo = " Zul'Gurub, Onyxia, Ragnaros, Blackwing Lair, Naxxramas, Scholomance, Stratholme."
        self.assertTrue(wow_vocab.is_prompt_echo(echo, prompt, hot))
        self.assertEqual(cf_voice.finish(echo, prompt, hot), "", "the prompt heard back on silence: nothing typed")
        self.assertFalse(wow_vocab.is_prompt_echo("LFG Deadmines need a tank", prompt, hot), "a short real line is kept")
        self.assertEqual(cf_voice.finish(" Need a heal over here.", prompt, hot), "Need a heal over here.")

    def test_every_engine(self):
        """"All versions": every engine choice gets the fix pass; Whisper ones
        the prompt (and hotwords when this faster-whisper takes them), Parakeet none."""
        import cf_voice
        calls = []

        class FakeWhisper:
            def transcribe(self, audio, language=None, beam_size=None, without_timestamps=None,
                           condition_on_previous_text=None, initial_prompt=None, temperature=None,
                           no_speech_threshold=None, log_prob_threshold=None, hotwords=None):
                calls.append({"prompt": initial_prompt, "hotwords": hotwords})
                return [type("S", (), {"text": " lfg zoo gurub"})()], None

        class OldWhisper:
            def transcribe(self, audio, **kw):
                if "hotwords" in kw:
                    raise TypeError("unexpected keyword argument 'hotwords'")
                calls.append({"prompt": kw.get("initial_prompt"), "hotwords": None})
                return [type("S", (), {"text": " ore grimmar"})()], None

        class FakeParakeet:
            def recognize(self, audio, sample_rate=None):
                return "L F G dead mines"

        for name in core.MODELS:
            calls.clear()
            e = cf_voice.Engine.__new__(cf_voice.Engine)
            e.name, e.kind, e._prompts = name, ("parakeet" if name == core.PARAKEET else "whisper"), {}
            e.model = FakeParakeet() if e.kind == "parakeet" else FakeWhisper()
            e.hotwords_ok = e.kind == "whisper"
            prompt, hot = e.prompt(True, ("Diail",))
            raw = e.recognize(None, prompt, hot)
            text = cf_voice.finish(raw, prompt, hot, True, ("Diail",))
            if e.kind == "parakeet":
                self.assertEqual((prompt, hot), (None, None), "Parakeet takes no prompt")
                self.assertEqual(text, "LFG Deadmines", "but gets the fix pass")
            else:
                self.assertIn("Orgrimmar", calls[0]["prompt"], name)
                self.assertEqual(calls[0]["hotwords"], "Diail", name)
                self.assertEqual(len(calls), 2 if name in ("tiny.en", "base.en") else 1,
                                 "the quick ones are also heard without the prompt")
                self.assertEqual(text, "LFG Zul'Gurub", name)
        # an older faster-whisper with no hotwords: the words go in the prompt instead
        e = cf_voice.Engine.__new__(cf_voice.Engine)
        e.name, e.kind, e._prompts, e.model, e.hotwords_ok = "tiny.en", "whisper", {}, OldWhisper(), True
        prompt, hot = e.prompt(True, ("Diail",))
        self.assertEqual(cf_voice.finish(e.recognize(None, prompt, hot), prompt, hot), "Orgrimmar")
        self.assertTrue(any(c["prompt"].startswith("Diail") for c in calls))
        self.assertFalse(e.hotwords_ok, "remembered")

    def test_prompt_never_wins_unsure(self):
        """(10-24, owner: "TERRIBLE, it's not even picking up what I'm saying")
        the line heard without the prompt is kept when the engine is surer of it."""
        import cf_voice
        # measured on tiny.en: the prompt's bad line was the less sure one
        self.assertEqual(cf_voice.better("Is that a tour in Oranite Elf?", -0.56, "Is that a tour in or a night elf?", -0.34)[0],
                         "Is that a tour in or a night elf?")
        self.assertEqual(cf_voice.better("Looking for group, Zul'Gurub, need a tank.", -0.08, "Looking for group. Zold Gerrov.", -0.63)[0],
                         "Looking for group, Zul'Gurub, need a tank.")
        self.assertEqual(cf_voice.better("Stormwind, Arthas,", None, "Let's meet in Stormwind and talk to Arthas", None)[0],
                         "Let's meet in Stormwind and talk to Arthas", "no numbers: the clearly fuller one")
        self.assertEqual(cf_voice.better("need a heal", None, "need a heel", None), ("need a heal", None))

    def test_suspicious_lines(self):
        """(10-24 heard.log, Whisper small: 6.4 s of talking -> "Stormwind, Arthas,")"""
        import cf_voice, wow_vocab
        prompt, hot = wow_vocab.build_prompt([])
        self.assertTrue(cf_voice.suspicious("Stormwind, Arthas,", 6.4, prompt))
        self.assertTrue(cf_voice.suspicious("Stormwind, Stormwind, Arthas, Quest.", 2.0, prompt), "a word twice in a row")
        self.assertTrue(cf_voice.suspicious("Orgrimmar, Stormwind", 1.5, prompt), "nearly all prompt words")
        self.assertIsNone(cf_voice.suspicious("Let's go to Orgrimmar.", 2.2, prompt))
        self.assertIsNone(cf_voice.suspicious("Hey, how are you doing?", 2.0, prompt))
        self.assertIsNone(cf_voice.suspicious("Thank you.", 0.8, prompt))

    def test_every_press_logged(self):
        """(10-24: every press in heard.log: engine, WoW words, the prompt used,
        raw, typed, and why nothing / what was tried again)"""
        import cf_voice, wow_vocab
        prompt, hot = wow_vocab.build_prompt(["Diail"])
        line = cf_voice.heard_line(" lfg zoo gurub", "LFG Zul'Gurub", 2.3, engine="small.en", wow_words=True,
                                   last={"prompt": prompt, "hotwords": hot, "speech": 1.9, "logprob": -0.2,
                                         "retry": "always checked", "without_prompt": " lfg zoo guru", "kept": "with prompt"},
                                   took=0.4, counter=lambda t: 154)
        for part in ("engine=small.en", "wow=on", "prompt=154 tok", "hot='Diail'", "raw=' lfg zoo gurub'",
                     "typed=\"LFG Zul'Gurub\"", "retry=always checked", "kept=with prompt", "speech=1.9s", "took=0.40s"):
            self.assertIn(part, line)
        line = cf_voice.heard_line("", "", 1.0, engine=core.PARAKEET, wow_words=False, dropped="nothing recognised")
        for part in ("engine=parakeet", "wow=off", "prompt=none", "dropped=nothing recognised"):
            self.assertIn(part, line)
        self.assertEqual(cf_voice.finish_why("", prompt)[1], "nothing recognised")
        self.assertEqual(cf_voice.finish_why("[BLANK_AUDIO]", prompt)[1], "only noise tags / symbols")
        self.assertEqual(cf_voice.finish_why(" " + wow_vocab.PROMPT_LINES[0], prompt)[1], "the prompt heard back (not speech)")
        self.assertEqual(cf_voice.finish_why(" hi there", prompt), ("hi there", None))
        with tempfile.TemporaryDirectory() as d:
            os.environ["CF_HEARD_LOG"] = os.path.join(d, "sub", "heard.log")
            try:
                cf_voice.log_heard(" hi", "hi", 1.0, engine="tiny.en", wow_words=True, last={"prompt": prompt})
                cf_voice.log_heard("EARLY held 0.10 s", "", 0.1)
                with open(os.environ["CF_HEARD_LOG"], encoding="utf-8") as f:
                    lines = f.read().splitlines()
            finally:
                del os.environ["CF_HEARD_LOG"]
        self.assertEqual(len(lines), 2)
        self.assertIn("engine=tiny.en", lines[0])
        self.assertIn("EARLY", lines[1])

    def test_ab_spoken_clips(self):
        """WoW words on is never worse than off: Windows' own voices say chat
        lines (WoW and plain), clean and quiet + noisy with a long tail (as
        when a key is held after speaking); tiny.en hears each with WoW words
        off and on. Only with Windows' speech and the model already on this PC."""
        import glob, subprocess, re
        if sys.platform != "win32":
            self.skipTest("Windows only")
        snaps = glob.glob(os.path.join(os.environ.get("APPDATA", ""), "CFBackButtons", "models", "*-tiny.en", "snapshots", "*", "model.bin"))
        if not snaps:
            self.skipTest("tiny.en not on this PC")
        import numpy as np, wave
        import cf_voice
        from faster_whisper import WhisperModel
        lines = [("Let's go to Orgrimmar and then Thunder Bluff.", "Let's go to Orgrimmar and then Thunder Bluff."),
                 ("Looking for group, Zul Gurub, need a tank.", "Looking for group, Zul'Gurub, need a tank."),
                 ("Is that a Tauren or a night elf?", "Is that a Tauren or a night elf?"),
                 ("Anyone want to run Scholomance or Stratholme tonight?", "Anyone want to run Scholomance or Stratholme tonight?"),
                 ("Hey, how are you doing?", "Hey, how are you doing?"),
                 ("I'm not really sure why it didn't type everything I said.", "I'm not really sure why it didn't type everything I said."),
                 ("Thank you.", "Thank you.")]
        folder = os.path.join(tempfile.gettempdir(), "cf_voice_clips")
        os.makedirs(folder, exist_ok=True)
        todo = [(i, say) for i, (say, _) in enumerate(lines) if not os.path.exists(os.path.join(folder, "c%d.wav" % i))]
        if todo:
            script = ["Add-Type -AssemblyName System.Speech"]
            for i, say in todo:
                script += ["$s = New-Object System.Speech.Synthesis.SpeechSynthesizer",
                           "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, 16, 1)",
                           "$s.SetOutputToWaveFile('%s', $f)" % os.path.join(folder, "c%d.wav" % i),
                           "$s.Speak('%s')" % say.replace("'", "''"), "$s.Dispose()"]
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "; ".join(script)],
                               capture_output=True, timeout=120)
            if r.returncode != 0:
                self.skipTest("Windows speech not available")

        def words(t):
            return re.sub(r"[^a-z0-9 ]", "", re.sub(r"[-:]", " ", t.lower()).replace("'", "")).split()

        def errors(ref, hyp):
            r, h = words(ref), words(hyp)
            d = list(range(len(h) + 1))
            for i in range(1, len(r) + 1):
                prev, d[0] = d[0], i
                for j in range(1, len(h) + 1):
                    prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            return d[len(h)]

        def clip(i, hard):
            w = wave.open(os.path.join(folder, "c%d.wav" % i))
            a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
            w.close()
            if not hard:
                return np.concatenate([np.zeros(6400, np.float32), a, np.zeros(4800, np.float32)])
            rng = np.random.default_rng(i)
            a = a / (np.max(np.abs(a)) + 1e-9) * 0.1
            x = np.concatenate([np.zeros(6400, np.float32), a, np.zeros(56000, np.float32)])
            noise = rng.normal(0, 1, x.size).astype(np.float32)
            return (x + noise * (np.sqrt(np.mean(a ** 2)) / 4 / np.std(noise))).astype(np.float32)

        e = cf_voice.Engine.__new__(cf_voice.Engine)
        e.name, e.kind, e._prompts, e.hotwords_ok = "tiny.en", "whisper", {}, True
        e.model = WhisperModel(os.path.dirname(snaps[0]), device="cpu", compute_type="int8")
        total = {False: 0, True: 0}
        worse = []
        for i, (_, ref) in enumerate(lines):
            for hard in (False, True):
                audio = clip(i, hard)
                got = {}
                for on in (False, True):
                    prompt, hot = e.prompt(on, ())
                    got[on] = cf_voice.finish(e.recognize(audio, prompt, hot), prompt, hot, on, ())
                    total[on] += errors(ref, got[on])
                if errors(ref, got[True]) > errors(ref, got[False]) + 1:
                    worse.append((ref, hard, got))
        print("  spoken clips, word errors: WoW words off %d, on %d" % (total[False], total[True]))
        self.assertLessEqual(total[True], total[False], "WoW words on is no worse overall")
        self.assertEqual(worse, [], "and no line is clearly worse")

    def test_voice_settings(self):
        import cf_voice
        v = cf_voice.Voice(lambda text: None, lambda text, took: None)
        self.assertEqual((v.wow_words, v.custom_words), (True, ()), "on to start")
        v.set_words(False, ["Diail", "", "diail"])
        self.assertEqual((v.wow_words, v.custom_words), (False, ("Diail",)))

    def test_fast_enough(self):
        import time, wow_vocab
        wow_vocab.correct("warm up", ["Diail"])
        t = time.time()
        for heard, _ in self.MISHEARD:
            wow_vocab.correct(heard, ["Diail"])
        self.assertLess((time.time() - t) / len(self.MISHEARD), 0.02, "well under 20 ms a line")


class Feedback310(unittest.TestCase):
    """3.10: the #cf-voice feedback of 12-17."""

    def test_digits(self):
        import cf_text
        self.assertEqual(cf_text.to_digits("pull in ten"), "pull in 10")
        self.assertEqual(cf_text.to_digits("twenty five gold each"), "25 gold each")
        self.assertEqual(cf_text.to_digits("one hundred and fifty"), "150")
        self.assertEqual(cf_text.to_digits("that one is mine"), "that one is mine")
        self.assertEqual(cf_text.to_digits("no one here"), "no one here")
        self.assertEqual(cf_text.to_digits("Sell for nine silver."), "Sell for 9 silver.")
        self.assertEqual(cf_text.to_digits("tio silver styck", "sv"), "10 silver styck")
        self.assertEqual(cf_text.to_digits("een stuk voor tien", "nl"), "een stuk voor 10")

    def test_style(self):
        import cf_text
        self.assertEqual(cf_text.write_line("/p Hello there, ready to pull in ten?", "casual"), "/p hello there ready to pull in 10")
        self.assertEqual(cf_text.write_line("/p Ready at 10:30, 2.5 k.", "casual"), "/p ready at 10:30 2.5 k")
        self.assertEqual(cf_text.write_line("/g See you soon.", "nostop"), "/g See you soon")
        self.assertEqual(cf_text.write_line("Are you coming?", "nostop"), "Are you coming?")
        self.assertEqual(cf_text.write_line("/p ...", "casual"), None)
        self.assertEqual(cf_text.write_line("Привет, Друзья!", "casual", lang="ru"), "привет друзья")

    def test_swaps(self):
        import cf_text
        swaps = cf_text.parse_swaps("them = dem\nyou -> ya\nare you=r u\nbroken line")
        self.assertEqual(len(swaps), 3)
        self.assertEqual(cf_text.write_line("Are you coming with them?", "normal", True, swaps), "R u coming with dem?")
        self.assertEqual(cf_text.apply_swaps("youth and you", [("you", "ya")]), "youth and ya")

    def test_wrong_script(self):
        import cf_text
        import cf_voice
        self.assertTrue(cf_text.wrong_script("Hello my friend how are you", "ru"))
        self.assertFalse(cf_text.wrong_script("Привет, идём в Deadmines", "ru"))
        self.assertFalse(cf_text.wrong_script("Hello", "de"))
        text, why = cf_voice.finish_why("Hello my friend how are you", lang="ru")
        self.assertEqual(text, "")
        self.assertIn("another language", why)

    def test_wow_window(self):
        self.assertTrue(core.is_wow_window("Wow.exe"))
        self.assertTrue(core.is_wow_window("C:/Games/WowClassic.exe"))
        self.assertFalse(core.is_wow_window("Discord.exe", "World of Warcraft"))
        self.assertTrue(core.is_wow_window("", "World of Warcraft"))
        self.assertFalse(core.is_wow_window("", "Discord"))

    def test_translate(self):
        self.assertEqual(core.translate_targets("ja"), ["en"])
        self.assertIn("sv", core.translate_targets("en"))
        self.assertEqual(core.engine_to_load({"talk_language": "en", "talk_translate": "de", "talk_model": core.MOONWOW}), "canary")
        self.assertEqual(core.engine_to_load({"talk_language": "ja", "talk_translate": "en", "talk_model": "large-v3-turbo"}), "small")
        self.assertEqual(core.engine_to_load({"talk_language": "ja", "talk_translate": "en", "talk_model": "medium"}), "medium")
        self.assertEqual(core.engine_to_load({"talk_language": "de", "talk_model": "small"}), "small")
        self.assertEqual(core.typed_language({"talk_language": "nl", "talk_translate": "en"}), "en")
        self.assertEqual(core.typed_language({"talk_language": "ja", "talk_translate": "de"}), "ja")
        # translated into German: the German channel words route it
        self.assertEqual(core.route_text("Gruppe, bereit zum Pull", "say", "de"), "/p Bereit zum Pull")

    def test_settings_defaults(self):
        cfg = core.load_config(os.path.join(tempfile.mkdtemp(), "none.json"))
        self.assertEqual((cfg["talk_style"], cfg["talk_digits"], cfg["talk_swaps"], cfg["talk_translate"], cfg["talk_wow_only"]),
                         ("normal", True, [], None, False))

    def test_swedish(self):
        self.assertIn("sv", core.LANGUAGE_NAME)
        self.assertEqual(core.route_text("Grupp, vi är redo", "say", "sv"), "/p Vi är redo")
        self.assertIsNone(core.route_text("avbryt", "say", "sv"))

    def test_other_words(self):
        import wow_vocab
        self.assertEqual(wow_vocab.correct_other("Mijn hardstone heeft nog cooldown.", "nl"), "Mijn Hearthstone heeft nog cooldown.")
        self.assertEqual(wow_vocab.correct_other("Ragnaros geeft goede lood.", "nl"), "Ragnaros geeft goede loot.")
        self.assertEqual(wow_vocab.correct_other("Laten we naar iron forge gaan.", "nl"), "Laten we naar Ironforge gaan.")
        self.assertEqual(wow_vocab.correct_other("Zie je in Orgrimar.", "nl"), "Zie je in Orgrimmar.")
        # German players have their own names: left alone
        self.assertEqual(wow_vocab.correct_other("Wir gehen nach Sturmwind.", "de"), "Wir gehen nach Sturmwind.")


class Talk3122(unittest.TestCase):
    """3.12.2: spoken punctuation (veldi420), a talk key from a list and short taps (baharris906172, ROG Ally)."""

    def test_marks(self):
        import cf_text
        w = lambda t, how="normal", **k: cf_text.write_line(t, how, marks=True, **k)
        for said, want in (("Are you ready question mark", "Are you ready?"), ("Are you ready? Question mark.", "Are you ready?"),
                           ("/p Wait, comma, tank first.", "/p Wait, tank first."), ("Nice one exclamation point", "Nice one!"),
                           ("Ready question mark let's go exclamation mark", "Ready? Let's go!"), ("Question mark", "?"),
                           ("Can someone summon me ?", "Can someone summon me?"), ("What question mark!", "What?!"),
                           ("What question mark question mark", "What??"), ("What question mark exclamation mark", "What?!"),
                           ("pull in ten question mark", "pull in 10?"), ("/g Question-mark.", "/g ?"),
                           ("There is a question mark over his head.", "There is a question mark over his head."),
                           ("So many question marks.", "So many question marks."), ("Keep your dots up.", "Keep your dots up."),
                           ("He is in command.", "He is in command.")):
            self.assertEqual(w(said), want)
        self.assertEqual(w("Are you there, question mark.", "casual"), "are you there?")
        self.assertEqual(w("Hey comma come here.", "casual"), "hey, come here")
        self.assertEqual(w("Ready question mark.", "nostop"), "Ready?")
        self.assertEqual(w("bereit question mark", lang="de"), "bereit question mark")
        self.assertEqual(cf_text.write_line("Ready question mark"), "Ready question mark")
        self.assertEqual(w("are you ready question mark", swaps=[("are you", "r u")]), "r u ready?")
        self.assertTrue(core.write_settings(core.load_config(os.path.join(tempfile.mkdtemp(), "none.json")))[4])

    def test_key_list(self):
        keys = core.keys_to_pick()
        self.assertEqual(sorted(keys), sorted(core.TALK_KEYS))
        self.assertEqual([core.key_name(k) for k in keys[:24]], ["F%d" % i for i in range(1, 25)])

    @unittest.skipUnless(sys.platform == "win32", "Windows")
    def test_short_tap(self):
        """A key down and up at once, sent by another program, is learned."""
        import ctypes, time, cf_keyhook
        h = cf_keyhook.KeyHook()
        h.start()
        time.sleep(0.5)
        if not h.ok:
            self.skipTest("no hook here")
        tap = lambda: [ctypes.windll.user32.keybd_event(0x87, 0, f, 0) for f in (0, 2)]  # (F24: does nothing)
        tap(); time.sleep(0.2)
        self.assertEqual(h.take_tapped(), set())  # (not learning: nothing is noted)
        h.learn(True); tap(); time.sleep(0.2)
        self.assertIn(0x87, h.take_tapped())
        h.learn(False)


class WindowsUpdate311(unittest.TestCase):
    """3.11: the Windows app updates itself from GitHub."""

    def test_newer(self):
        self.assertTrue(core.newer("v3.11", "3.10"))
        self.assertTrue(core.newer("3.10", "3.9"))
        self.assertFalse(core.newer("3.10", "3.10"))
        self.assertFalse(core.newer("3.9", "3.10"))
        self.assertTrue(core.newer("3.10.1", "3.10"))

    def test_pick(self):
        import cf_update
        rel = {"tag_name": "v9.0", "html_url": "https://x/rel", "assets": [
            {"name": "cf-voice.zip", "browser_download_url": "https://x/zip", "size": 5},
            {"name": "CFButtonsAndVoice.exe", "browser_download_url": "https://x/exe", "size": 7}]}
        self.assertEqual(cf_update.pick(rel, "3.11"), {"latest": "9.0", "url": "https://x/exe", "size": 7, "page": "https://x/rel"})
        self.assertIsNone(cf_update.pick(dict(rel, tag_name="v3.11"), "3.11"))
        self.assertIsNone(cf_update.pick(dict(rel, assets=rel["assets"][:1]), "3.11"))
        self.assertIsNone(cf_update.pick({}, "3.11"))

    def test_whole(self):
        import cf_update, tempfile
        d = tempfile.mkdtemp()
        good, bad = os.path.join(d, "a.exe"), os.path.join(d, "b.exe")
        open(good, "wb").write(b"MZ" + b"x" * 8)
        open(bad, "wb").write(b"<html>" + b"x" * 4)
        self.assertTrue(cf_update.whole(good, 10)[0])
        self.assertFalse(cf_update.whole(good, 11)[0])
        self.assertFalse(cf_update.whole(bad, 10)[0])

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_swap_running_file(self):
        """The swap renames an exe while it runs (as ours will be) and keeps one at the name."""
        import cf_update, shutil, subprocess as sp
        d = tempfile.mkdtemp()
        exe, new = os.path.join(d, "app.exe"), os.path.join(d, "app.exe.new")
        ping = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "PING.EXE")
        shutil.copy(ping, exe)
        open(new, "wb").write(b"MZnew")
        running = sp.Popen([exe, "-n", "3", "127.0.0.1"], stdout=sp.DEVNULL)
        started = []
        real = sp.Popen
        sp.Popen = lambda *a, **k: started.append(a[0])
        try:
            cf_update.swap(exe, new)
        finally:
            sp.Popen = real
            running.wait()
        self.assertEqual(open(exe, "rb").read(), b"MZnew")
        self.assertTrue(os.path.exists(exe + ".old"))
        self.assertEqual(started[0][:2], [exe, "--wait-pid"])

    def test_alive(self):
        import cf_update
        self.assertTrue(cf_update.alive(os.getpid()))
        self.assertFalse(cf_update.alive(999999))


class VoiceSample(unittest.TestCase):
    """The real speech engine on a spoken sample (made with Windows' own
    voice) - no microphone, no keys. Skipped without the sample."""

    def test_sample(self):
        import time, wave
        sample = os.environ.get("CF_VOICE_SAMPLE")
        if not sample or not os.path.exists(sample):
            self.skipTest("no sample")
        import numpy as np
        import cf_voice
        w = wave.open(sample)
        audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        statuses, heard, typed = [], [], []
        v = cf_voice.Voice(statuses.append, lambda text, took: heard.append((text, took)))
        v.load("tiny.en")
        for _ in range(600):
            if v.model is not None or not v.loading:
                break
            time.sleep(0.1)
        self.assertIsNotNone(v.model, statuses)
        # as if held: the recorded chunks, then let go
        class FakeStream:
            def stop(self): pass
            def close(self): pass
        v.stream, v.chunks, v.started, v.held = FakeStream(), [audio], time.time() - 5, True
        v.stop(typed.append)
        for _ in range(100):
            if heard:
                break
            time.sleep(0.05)
        text, took = heard[0]
        print("  heard %r in %.2f s" % (text, took))
        self.assertIn("heal", text.lower())
        self.assertEqual(typed, [text])
        self.assertLess(took, 1.0, "fast enough")
        # a slip of the button: nothing typed
        typed.clear()
        v.stream, v.chunks, v.started, v.held = FakeStream(), [audio[:1000]], time.time() - 0.1, True
        v.stop(typed.append)
        self.assertEqual(typed, [None])
        # the engine choice: Parakeet is one
        self.assertIn(core.PARAKEET, core.MODELS)


if __name__ == "__main__":
    unittest.main()
