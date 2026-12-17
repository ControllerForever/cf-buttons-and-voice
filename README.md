# CF Buttons and Voice

A free Windows companion app for **Controller Forever** (the World of Warcraft: Forever controller addon).

- **Voice chat:** hold a talk button, speak, let go - your words go into WoW chat. Speech is turned into text **on your own PC**; your voice never leaves your computer.
- **Back buttons** (optional): turns controller paddles / extra buttons that WoW can't see into keys Controller Forever can use.

**Download:** [Releases](https://github.com/ControllerForever/cf-buttons-and-voice/releases/latest) - get `CFButtonsAndVoice.exe` and run it. No install needed. The app isn't signed, so the first time Windows says "Windows protected your PC": click **More info**, then **Run anyway**. You're welcome to check it on [VirusTotal](https://www.virustotal.com) or build it yourself from this code.

**Updating (from 3.11):** when a new version is out, a gold bar at the top of the window says so. Press **Update to X**: the app downloads the new exe, swaps it in next to the old one and restarts itself, settings kept. (If the exe sits in a folder you can't write to, such as Program Files, the button opens the download page instead.) On 3.10 or older: download the new exe by hand once.

**Steam Deck / SteamOS:** the same app as a Decky Loader plugin, **CF Voice** - same languages, engines and settings, same version number (both update together). Install: [steamos/README.md](steamos/README.md).

## Quick start (voice)

1. Open `CFButtonsAndVoice.exe`. Keep it open while you play (minimised is fine).
2. **+ Add Talk Button**, then press the button you want to talk with and pick where it speaks to (see below).
3. Pick your **Microphone** and an **Engine** (see below). Press **Test** to check the mic.
4. In WoW: hold the talk button, speak, let go.

## Best settings with Controller Forever

**Talk button**
- Use a button that does nothing else in the game: a back paddle (set it up under Back Buttons first), an F key your controller software (Steam Input, iCUE...) sends for a paddle, a mouse side button, or **any keyboard key** you don't use (a numpad key, say).
- A keyboard key that would type (letters, numbers, numpad...) only talks while the app is open: the game doesn't get it, so a held Numpad 5 won't type 55555 into chat. F keys and mouse buttons still reach the game too.
- In Controller Forever, put the **Voice Talk (app button)** bind on that same button (All Keybinds, Windows group). It does nothing itself - it keeps the spot so you don't put a spell there, and shows the picture.
- Hold LT or RT while you press **+ Add Talk Button** to make a trigger combination (for example LT + a paddle).

**Speaks to** (one talk button each, if you like)
- **Group (auto)** - raid in a raid, instance chat in a dungeon, party in a party, say when alone (uses Controller Forever's `/cfchat`). The best everyday choice.
- **Whisper target** - your target if it's a player, else the last person who whispered you (Controller Forever's `/cfw`).
- Or Say, Party, Raid, Guild, Instance, Yell, Reply, General, or the chat's own channel.
- You can also say the channel first: "party ready", "raid pull in ten", "whisper on my way". Say "cancel" to throw a line away.

**Switches**
- **Open chat when I press it** - on.
- **Send it when I let go** - on for quick chat; off if you like to check the line and press Enter yourself.
- **Close chat after sending** - on, so the controller goes straight back to playing.
- **Always listening** - on with a wired or USB headset (catches your first word); off with Bluetooth.
- **Show the words on screen** - shows what it heard near the bottom (WoW must be windowed or borderless).
- **WoW words** - on. Add your characters, guild and friends under **My words**.
- **Only type into WoW** - on if you also use Discord or a browser: when WoW isn't the window in front, nothing is typed anywhere.

**Writing** (3.10)
- **Text style** - *Normal* (as heard), *No full stops*, or *Casual*: all lowercase, no punctuation ("ready to pull in 10" instead of "Ready to pull in ten.").
- **Numbers as digits** - on: "pull in ten" is typed "pull in 10", "twenty five gold" is "25 gold" ("that one" stays a word).
- **Word swaps** - your own: one per line, `what it hears = what it types` (`them = dem`, `you = ya`, `are you = r u`). **Add troll talk** fills in a fun set.
- **Type it in** - live translation: speak your language, it's typed in another. Any language into English (Whisper), and English to and from Deutsch, Nederlands, Svenska, Français, Español, Italiano, Português and Русский (Canary, about 1 s). It's machine translation: short, simple lines come out best. Say the channel first in the language you speak ("Groep, ...") - it's translated along with the line.

**Engine**
| Engine | Speed (after you let go) | Notes |
|---|---|---|
| **Fast WoW (Moonshine, trained on WoW words)** | about 0.2 s | Recommended. Trained on thousands of WoW chat lines. Downloads about 300 MB the first time you pick it. |
| Accurate (Whisper small) | about 1 - 3 s | Slightly fewer mistakes, much slower. |
| Fastest (Whisper tiny) | under 1 s | Smallest download (75 MB). |
| Parakeet | about 0.4 s | Good plain English, no WoW word hints. About 600 MB. |

On our WoW test set (281 spoken lines, six voices and accents): Fast WoW 7.7% word errors in 0.2 s, Whisper small 7.0% in 1.1 s.

## Languages

**Language and microphone > Change** picks the language you speak: English, Deutsch, Nederlands, Svenska, Français, Español, Italiano, Português, Русский, 中文, 한국어, 日本語. For each language the engines are ranked on 90 spoken WoW chat lines (three native voices), and the recommended one is picked for you:

| Language | Recommended | Errors | Wait | Most accurate (slower) |
|---|---|---|---|---|
| English | Fast WoW | 7.7% | 0.2 s | Whisper small 7.0%, 1.1 s |
| Deutsch | Parakeet | 3.9% | 0.5 s | Whisper medium 3.3%, 3.3 s |
| Nederlands | Whisper small | 8.5% | 1.1 s | Whisper turbo 7.5%, 4.2 s; faster: Parakeet 11.4%, 0.4 s |
| Svenska | Whisper small | 16.2% | 1.4 s | Whisper turbo 12.9%, 6.2 s; faster: Parakeet 21.3%, 0.5 s |
| Français | Parakeet | 7.2% | 0.5 s | Whisper turbo 6.4%, 5.2 s |
| Español | Parakeet | 5.1% | 0.4 s | Whisper turbo 4.0%, 5.2 s |
| Italiano | Canary | 3.5% | 0.8 s | Whisper turbo 0.6%, 5.0 s |
| Português | Whisper small | 7.8% | 1.3 s | Whisper turbo 7.1%, 6.8 s |
| Русский | GigaAM | 8.2% | 0.2 s | Whisper turbo 5.4%, 9.1 s |
| 中文 | Moonshine | 27.3%* | 0.1 s | Whisper turbo 23.9%*, 8.6 s |
| 한국어 | Whisper small | 5.8%* | 1.2 s | Whisper turbo 3.7%*, 8.0 s |
| 日本語 | Moonshine | 11.9%* | 0.3 s | Whisper turbo 10.4%*, 5.1 s |

3.10: the WoW words now help other languages too (a short prompt of the game words players say, and for Dutch / Swedish a fix pass) - Whisper small went from 16% to 10% errors in Dutch, 13% to 8% in French, 8% to 5% in Italian, 12% to 8% in Portuguese. The Dutch and Swedish fixes were made from these same test lines, so expect a bit less in real chat.

\* character errors. "Say the channel first" and "cancel" work in every language ("Gruppe, wir sind bereit" goes to party). With **WoW words** on, Dutch and Swedish also get the game's English names put right ("hardstone" -> hearthstone, "iron forge" -> Ironforge, "Orgrimar" -> Orgrimmar); other languages keep their own game names.

**Microphone:** your headset's USB dongle or a wired mic. Avoid Bluetooth "Hands-Free" mics - they drop the game's sound to phone-call quality.

**If it hears you but types nothing in WoW:** run the app the same way as WoW / Battle.net - both as administrator, or neither.

## Back buttons (optional)

Click **BACK BUTTONS** at the bottom of the window to open that part.

1. **+ Add Back Button**, then press the back button.
2. Pick its name (L4, R4...) and the key it sends (F13 to start). Save.
3. In WoW: Controller Forever > Back Buttons > set up that back button and press it.

It only presses the key you picked, for as long as you hold the button. No macros, no repeats.

- **The Xbox button:** add it like a back button and name it Xbox; in WoW: Controller Forever > Buttons > Xbox Button. If the Xbox Game Bar opens too: Windows Settings > Gaming > Xbox Game Bar, turn off opening it with the controller button.
- **"That came in as A"** (or another button): your controller copies that button on the back button inside the controller itself (many GameSir and 8BitDo pads do). Try the controller's other modes (XInput / DInput / Switch) or its own app.
- **Nothing comes in:** that back button isn't sent to Windows in this mode. Try another mode, or Steam Input (set the back button to F13 there).

## Privacy

- Speech is turned into text on your PC (CPU). Nothing you say is sent anywhere.
- The only internet use is downloading the speech model you pick, once (from Hugging Face, or this project's GitHub release for Fast WoW), into `%APPDATA%\CFBackButtons\models`.
- Settings: `%APPDATA%\CFBackButtons\config.json`. Logs for troubleshooting: `heard.log` and `talk_log.txt` in the same folder. Delete them any time.

## Problems

Paste `%APPDATA%\CFBackButtons` into File Explorer's address bar and send `talk_log.txt` and `heard.log` in the Controller Forever Discord (#bug-reports), or open an issue here.

## Building it yourself

Windows, Python 3.13:

```
pip install pygame sounddevice numpy faster-whisper onnx-asr onnxruntime tokenizers hidapi pillow pyinstaller
python -m unittest test_core
python build.py
```

`build.py` runs the tests, then makes `CFButtonsAndVoice.exe` in this folder.

| File | What it does |
|---|---|
| `cf_backbuttons.py` | The window, controller reading, sending keys |
| `cf_backbuttons_core.py` | Settings, buttons, channels (no window; tested) |
| `cf_voice.py` | Microphone, speech engines, typing into chat |
| `cf_moonwow.py` | The Fast WoW engine (Moonshine on onnxruntime, whole line at once) |
| `cf_ui.py` | Smooth switches and rounded buttons |
| `wow_vocab.py`, `wow_english.py` | WoW words: game names, slang, known mishearings |
| `cf_hid.py` | Extra controller reading (HID) |
| `test_core.py` | Tests |

## Credits

See [CREDITS.md](CREDITS.md). Made by Diail for the Controller Forever community.

## License

MIT - see [LICENSE](LICENSE).
