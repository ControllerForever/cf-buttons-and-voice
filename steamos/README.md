# CF Voice for Steam Deck (SteamOS)

Voice chat for WoW Forever with Controller Forever, in Game Mode: **hold a button, speak, let go** - your words go into WoW chat. Speech is turned into text on your Deck by the **Fast WoW** engine (trained on WoW words); nothing you say leaves the Deck.

It's a [Decky Loader](https://decky.xyz) plugin. **Status: test version** - please tell us how it works in the Controller Forever Discord (#cf-voice).

## Install

1. Install Decky Loader if you don't have it: https://decky.xyz (follow its steps in Desktop Mode).
2. Back in Game Mode, open the Quick Access Menu (the **...** button) > **Decky** (plug icon) > gear icon.
3. Turn on **Developer mode** (General). A **Developer** section appears.
4. Developer > **Install Plugin from URL**, paste:
   `https://github.com/ControllerForever/cf-buttons-and-voice/releases/download/deck-v0.1.0/cf-voice.zip`
   and press **Install**. (Or download `cf-voice.zip` and use **Install Plugin from ZIP File**.)
5. Open **CF Voice** in the Decky list. The first time it downloads the Fast WoW model (about 300 MB) - wait for **Ready**.

## Use

- **Talk button:** L4 by default (a back button). **Set talk button**, close the menu, hold the button (or a combo like L1 + R1), then let go.
  Pick a button that does nothing in the game - in Steam Input, leave that back button unbound.
- **Speaks to:** Group (auto) = raid / instance chat / party / say for the group you're in (Controller Forever's `/cfchat`). Whisper target = your target or the last person who whispered you (`/cfw`). Or Say, Party, Raid, Guild...
- Say the channel first to switch: "party ready", "raid pull in ten", "whisper on my way". Say "cancel" to throw a line away.
- **Send it when I let go:** off = the line waits in chat for you to check and press Enter.

WoW must be in front (the game window has focus). Text goes in with a paste (Ctrl+V), so any keyboard layout works.

## How it works

The plugin reads the Deck's buttons straight from the controller (so it works whatever your Steam Input layout is), records your mic through PipeWire, turns the speech into text with Moonshine + our WoW adapter (onnxruntime, on the CPU), then presses Enter, pastes the line and presses Enter in the game. It needs Decky's root permission to read the controller.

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

Bundled: Python 3.11 (PSF), NumPy (BSD), ONNX Runtime (MIT), Hugging Face tokenizers (Apache-2.0), sounddevice (MIT), cffi (MIT), PortAudio (MIT). Clipboard and key helpers use SteamOS's own libX11 / libXtst. Speech model: Moonshine Streaming (MIT, Useful Sensors) + our WoW adapter (MIT).
