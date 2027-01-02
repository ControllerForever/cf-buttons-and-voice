# CF Voice for Steam Deck (SteamOS)

Voice chat for WoW Forever with Controller Forever, in Game Mode: **hold a button, speak, let go** - your words go into WoW chat. Speech is turned into text on your Deck; nothing you say leaves the Deck.

It's a [Decky Loader](https://decky.xyz) plugin and the Steam Deck twin of the Windows app: **the same languages, speech engines and settings, and the same version number** - both update together. **Status: test version** (not tried on many Decks yet) - please tell us how it works in the Controller Forever Discord (#cf-voice).

## Install

1. Install Decky Loader if you don't have it: https://decky.xyz (follow its steps in Desktop Mode).
2. Back in Game Mode, open the Quick Access Menu (the **...** button) > **Decky** (plug icon) > gear icon.
3. Turn on **Developer mode** (General). A **Developer** section appears.
4. Developer > **Install Plugin from URL**, paste:
   `https://github.com/ControllerForever/cf-buttons-and-voice/releases/latest/download/cf-voice.zip`
   and press **Install**. (Or download `cf-voice.zip` and use **Install Plugin from ZIP File**.)
5. Open **CF Voice** in the Decky list. The first time it downloads its speech model (Fast WoW for English, about 300 MB) - wait for **Ready**.

**Updating:** from 3.10 on, CF Voice checks GitHub for a newer version (when you open it, and every hour) and shows **Update to X** at the top: press it and confirm Decky's prompt. Your settings stay. (Or do step 4 again - the link always gets the newest version.)

## Use

- **Language:** pick yours under **Language > I speak** (English, Deutsch, Nederlands, Svenska, Français, Español, Italiano, Português, Русский, 中文, 한국어, 日本語). The best engine for it is picked for you; **Speech engine** lists them best first (times were measured on a PC - a Deck takes a bit longer). **Try it** shows what it hears.
- **Talk buttons:** L4 to start with. **+ Add talk button** for more (each speaks to its own channel), **Change button** / **Remove** for each. Close the menu, hold the button (or a combo like L1 + R1), then let go. Pick a button that does nothing in the game - in Steam Input, leave that back button unbound.
- **Press once to start, again to stop** (3.20) - off: hold the button while you speak. On: press it, speak, press it again; the second press counts as letting go. B cancels, and after a minute without a second press nothing is typed.
- **Other controllers:** Xbox, PlayStation, Switch Pro and most others work too, by cable, dongle or Bluetooth, docked or not. The same talk button works on both: L1 on the Deck is LB on an Xbox controller. The panel lists the controllers it reads.
- **Handhelds with SteamOS (ROG Ally, Legion Go...) and Steam Controllers (2015 and 2026)** work from 3.12.3, back buttons too. The two grips of the 2015 Steam Controller are L4 and R4.
- **Speaks to:** Group (auto) = raid / instance chat / party / say for the group you're in (Controller Forever's `/cfchat`). Whisper target = your target or the last person who whispered you (`/cfw`). Or Say, Party, Raid, Guild...
- Say the channel first to switch: "party ready", "raid pull in ten", "whisper on my way". Say "cancel" to throw a line away, also at the end of it ("hello everyone, cancel"), or press B while the line is in chat: it's deleted and chat closes.
- With **Send when I let go** off, the line waits in chat: tap your talk button to send it, hold it for half a second to delete it.
- **Sending:** Open chat when I press it, Send it when I let go (off = the line waits in chat for you to check; tap your talk button to send it, hold it to delete it), Wait before sending (tap your talk button in that time to throw the line away), Close chat after sending (on from 3.21: WoW can leave chat open, and your camera stick does nothing until it closes), Only type into WoW (in Desktop Mode, Discord or a browser in front gets nothing), Type the letters instead of pasting (when you stream WoW from a PC with Moonlight: that PC has its own clipboard).
- **Type it in:** live translation - speak your language, typed in another (any language into English; English to and from the European languages).
- **Writing:** Text style (Normal / No full stops / Casual = lowercase, no punctuation), Numbers as digits ("pull in 10"), Spoken punctuation (say "question mark"), Word swaps (`them = dem, you = ya`).
- **Voice commands** (from 3.14, English): said by themselves they are done instead of typed: "invite", "trade", "duel" (your target), "skull" or any other mark, "ready check", "roll", "wave", "bags", "map", "spellbook", "close all"... "Say invite" types the word. My commands takes your own (`mount up = /cast Pinto`). **Send commands right away** (3.15, off): commands don't wait for your tap. Windows open with the key you have for them in WoW.
- **Listening:** Always listening (wired / USB mic: catches the first word), Beep volume (Off / Quiet / Normal / Loud), Show the words on screen (a Steam notification with each line), Microphone, Test microphone.
- **Phone:** your phone as a microphone and buttons. Android: **Connect an Android phone**, point the camera at the code for the app, open it, and press Yes on both when the numbers match. iPhone or iPad (3.19): **Connect an iPhone or iPad**, point the camera at the code and tap the link. More in the [main README](../README.md#your-phone).
- **Words:** WoW words (zones, spells, LFG / OOM... spelt the game's way) and Your own words (characters, guild, friends).

WoW must be in front (the game window has focus). Text goes in with a paste (Ctrl+V), so any keyboard layout works.

## How it works

The plugin reads the Deck's buttons straight from the controller (so it works whatever your Steam Input layout is), records your mic through PipeWire, turns the speech into text with Moonshine + our WoW adapter (onnxruntime, on the CPU), then presses Enter, pastes the line and presses Enter in the game. It needs Decky's root permission to read the controller. The speech part is the Windows app's own code (`cf_voice.py`, `cf_backbuttons_core.py` in the folder above), so both work the same way.

## Problems

Decky's log: `~/homebrew/logs/cf-voice/`. Send it in #cf-voice on the Controller Forever Discord.

## Building

```
npm install && npm run build              # the panel -> dist/index.js
docker build -t cf-voice-runtime build    # SteamOS runtime (Python 3.11, onnxruntime, PortAudio)
docker create --name cfv cf-voice-runtime && docker cp cfv:/out runtime && docker rm cfv
python package.py runtime                 # -> out/cf-voice.zip
python tests/test_backend.py
```

## Credits

The Steam Deck techniques (reading the Deck's buttons from hidraw, reaching the player's PipeWire and display from Decky, pasting into Proton games under gamescope, the two-process runtime) come from **[Decktation](https://github.com/silverfoxy/decktation)** by silverfoxy (MIT). Thank you!

Bundled: Python 3.11 (PSF), NumPy (BSD), ONNX Runtime (MIT), Hugging Face tokenizers + huggingface_hub (Apache-2.0), faster-whisper (MIT), CTranslate2 (MIT), PyAV (BSD), onnx-asr (MIT), moonshine-voice (MIT code; its Japanese / Chinese models: Moonshine Community License), sounddevice (MIT), cffi (MIT), PortAudio (MIT). Clipboard and key helpers use SteamOS's own libX11 / libXtst. Speech model: Moonshine Streaming (MIT, Useful Sensors) + our WoW adapter (MIT).
