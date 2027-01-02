# CF Buttons and Voice

A free Windows companion app for **Controller Forever** (the World of Warcraft: Forever controller addon).

- **Voice chat:** hold a talk button, speak, let go - your words go into WoW chat. Speech is turned into text **on your own PC**; your voice never leaves your computer.
- **Back buttons** (optional): turns controller paddles / extra buttons that WoW can't see into keys Controller Forever can use.

**Download:** [Releases](https://github.com/ControllerForever/cf-buttons-and-voice/releases/latest) - get `CFButtonsAndVoice.exe` and run it. No install needed. The app isn't signed, so the first time Windows says "Windows protected your PC": click **More info**, then **Run anyway**. You're welcome to check it on [VirusTotal](https://www.virustotal.com) or build it yourself from this code.

**Updating (from 3.11):** when a new version is out, a gold bar at the top of the window says so. Press **Update to X**: the app downloads the new exe, swaps it in next to the old one and restarts itself, settings kept. (If the exe sits in a folder you can't write to, such as Program Files, the button opens the download page instead.) On 3.10 or older: download the new exe by hand once.

**Steam Deck / SteamOS:** the same app as a Decky Loader plugin, **CF Voice** - same languages, engines and settings, same version number (both update together). Install: [steamos/README.md](steamos/README.md).

**Your phone:** an Android app, or a page for iPhone and iPad, that talks and presses buttons for you in WoW on your PC or Steam Deck. See [Your phone](#your-phone).

## Quick start (voice)

1. Open `CFButtonsAndVoice.exe`. Keep it open while you play (minimised is fine).
2. **+ Add Talk Button**, then press the button you want to talk with and pick where it speaks to (see below).
3. Pick your **Microphone** and an **Engine** (see below). Press **Test** to check the mic.
4. In WoW: hold the talk button, speak, let go. Rather not hold it? Turn on Voice > Listening > **Press once to start, again to stop**.

## Best settings with Controller Forever

**Talk button**
- Use a button that does nothing else in the game: a back paddle (set it up under Back Buttons first), an F key your controller software (Steam Input, iCUE...) sends for a paddle, a mouse side button, or **any keyboard key** you don't use (a numpad key, say).
- A keyboard key that would type (letters, numbers, numpad...) only talks while the app is open: the game doesn't get it, so a held Numpad 5 won't type 55555 into chat. F keys and mouse buttons still reach the game too.
- In Controller Forever, put the **Voice Talk (app button)** bind on that same button (All Keybinds, Windows group). It does nothing itself - it keeps the spot so you don't put a spell there, and shows the picture.
- **Paddle not picked up?** Press **Pick a key** and choose the key its program sends. On a **ROG Ally**, a button set up for one game in Armoury Crate only works while that game is in front: set it under Settings > Control Mode > Configure too, for Gamepad Mode and Desktop Mode, and turn off Set as Secondary Function.
- Hold LT or RT while you press **+ Add Talk Button** to make a trigger combination (for example LT + a paddle).

**Speaks to** (one talk button each, if you like)
- **Group (auto)** - raid in a raid, instance chat in a dungeon, party in a party, say when alone (uses Controller Forever's `/cfchat`). The best everyday choice.
- **Whisper target** - your target if it's a player, else the last person who whispered you (Controller Forever's `/cfw`).
- Or Say, Party, Raid, Guild, Instance, Yell, Reply, General, or the chat's own channel.
- You can also say the channel first: "party ready", "raid pull in ten", "whisper on my way". Say "cancel" to throw a line away, also at the end of it ("hello everyone, cancel"), or press B while the line is in chat: it's deleted and chat closes.
- With **Send when I let go** off, the line waits in chat: tap your talk button to send it, hold it for half a second to delete it.
- **Open mic on Discord?** Turn on Voice > Listening > Mute me in Discord while I talk, and follow the short setup (Windows).

**Switches**
- **Open chat when I press it** - on.
- **Send it when I let go** - on for quick chat; off if you like to check the line first: press your talk button again (or Enter) to send it.
- **Close chat after sending** - on (from 3.21; it was off before). WoW can leave chat open after a line, and while it's open your camera stick does nothing. It uses WoW's "/" key, see below. No plain / key? Then it does nothing until you switch it off and on again yourself; it then presses Escape, which opens the game menu if your chat closes by itself.
- **Closing chat** (3.15) - WoW can't tell the app whether chat is open, so the app uses WoW's own "/" key (Open Chat Slash) and takes the / away again: chat is then open for sure, and one Escape closes it. No plain / key on your keyboard, or no key set for it in WoW? Then chat opens when you let go instead of when you press.
- **Press once to start, again to stop** (3.20) - off: hold the button while you speak. On: press it, speak, press it again; the second press counts as letting go. B or Escape cancels, and after a minute without a second press nothing is typed.
- **Always listening** - on with a wired or USB headset (catches your first word); off with Bluetooth.
- **Show the words on screen** - shows what it heard, at the top, middle or bottom, or anywhere you drag it with **Move it** (WoW must be windowed or borderless).
- **WoW words** - on. Add your characters, guild and friends under **My words**.
- **Only type into WoW** - on if you also use Discord or a browser: when WoW isn't the window in front, nothing is typed anywhere.
- **Type the letters instead of pasting** - on if WoW runs on another PC and you stream it to this one (Moonlight): that PC has its own clipboard. Accents a keyboard has no key for are left off.

**Writing** (3.10)
- **Text style** - *Normal* (as heard), *No full stops*, or *Casual*: all lowercase, no punctuation ("ready to pull in 10" instead of "Ready to pull in ten.").
- **Numbers as digits** - on: "pull in ten" is typed "pull in 10", "twenty five gold" is "25 gold" ("that one" stays a word).
- **Spoken punctuation** (English, from 3.12.2) - on: say "question mark", "exclamation mark" or "comma" and it types the mark, in every text style. "A question mark" stays words. The engines also put marks in by themselves; Casual takes those out, and with Fast WoW sometimes a said one too.
- **Word swaps** - your own: one per line, `what it hears = what it types` (`them = dem`, `you = ya`, `are you = r u`). **Add troll talk** fills in a fun set.
- **Voice commands** (from 3.14, English) - said by themselves, they are done instead of typed: "invite", "trade", "inspect", "follow", "duel" (your target), "skull" or any other mark, "ready check", "roll", "wave" (clear actions; "emote ready" for any WoW emote), and windows: "bags", "map", "spellbook" (Controller Forever's own if you have it), "close all"... In a longer line they stay words, and "say invite" types the word. Chat page: What you can say has the list, My commands takes your own ("mount up = /cast Pinto", any language). Windows open with the key you have for them in WoW. **Send commands right away** (3.15, off): commands don't wait for your tap, normal lines still do. With the Fast WoW engine a short line that sounds like a command is taken as that command (3.15.2), also when the words came back wrong. No spells or targeting built in.
- **Type it in** - live translation: speak your language, it's typed in another. Any language into English (Whisper), and English to and from Deutsch, Nederlands, Svenska, Français, Español, Italiano, Português and Русский (Canary, about 1 s). It's machine translation: short, simple lines come out best. Say the channel first in the language you speak ("Groep, ...") - it's translated along with the line.

**Engine**
| Engine | Speed (after you let go) | Notes |
|---|---|---|
| **Fast WoW (Moonshine, trained on WoW words)** | about 0.2 s | Recommended. Trained on thousands of WoW chat lines. Downloads about 300 MB the first time you pick it. |
| Accurate (Whisper small) | about 1 - 3 s | Slightly fewer mistakes, much slower. |
| Fastest (Whisper tiny) | under 1 s | Smallest download (75 MB). |
| Parakeet | about 0.4 s | Good plain English, no WoW word hints. About 600 MB. |

On our WoW test set (281 spoken lines, six voices and accents): Fast WoW 7.7% word errors in 0.2 s, Whisper small 7.0% in 1.1 s.

## Your phone

Your phone as a microphone and a set of buttons for WoW: talk into it, type on it, or tap Invite, Ready Check, Skull, Bags and the rest. Good on a couch, on a tablet, or when you stream WoW.

For an Android phone (Android 8 or newer):

1. On the PC: **Phone > Connect a phone**. Point the phone's camera at the code to get the app (`CF-Voice-Phone.apk`, also on the [Releases](https://github.com/ControllerForever/cf-buttons-and-voice/releases/latest) page). It isn't in the Play Store, so Android asks if your browser may install apps.
2. Open **CF Voice** on the phone. On the same Wi-Fi your PC finds it by itself.
3. Both show the same six digits: press **Yes** on both. From then on it connects by itself.

- **Talk:** hold the big button and speak. Your words come up to check first; **Just send** skips that. Slide your finger away to throw it out. Settings has **Tap to talk**.
- **Commands:** one tap, one action. Hold a button to make it a favourite. Your own commands from My commands are there too.
- **iPhone or iPad:** pick **iPhone or iPad** under **Connect a phone** and point the camera at the code. It opens a page in Safari with the same buttons; **Share > Add to Home Screen** keeps it as an app. To talk, tap the talk button and then the microphone on the keyboard. Windows may ask once if CF Voice may be reached: press **Allow**. The page comes from your own PC and only works on your own network. Every tap is signed with the key in that code, so nobody else on the network can press anything, but what you send isn't hidden from people on the same Wi-Fi (the Android app does encrypt it).
- **Doesn't show up?** Guest Wi-Fi often keeps devices apart. Type the address the phone shows on your PC (also for Tailscale and the like).
- **Private:** the phone and your PC talk to each other directly, encrypted, and nothing goes over the internet. Your PC turns the speech into text, as always. Only phones you said Yes to can do anything, and only what's on their buttons or a line of chat.
- WoW must be the window in front on your PC.

To build it: `python phone/build.py` (needs the Android SDK build tools, Kotlin and a JDK).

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

**If it hears you but types nothing in WoW:** run the app the same way as WoW / Battle.net - both as administrator, or neither. The app tells you when that's the reason.

## Gyro aim (optional, from 3.11)

Turn the controller to move the mouse, like Steam Input's Gyro to Mouse, without Steam. For Controller Forever's **Healing Stick** (Moves With: Gyro). Works with a DualSense (and Edge), DualShock 4 and Switch Pro Controller, by USB or Bluetooth. New, not tried on every pad yet.

- **Gyro on:** Off, Always, While RT / LT is held, While a button is held, or A button turns it on / off (**Gyro button**: a back button with no key on it is best).
- **Speed** (mouse pixels per degree), **Left / right with** Turn (yaw) or Lean (roll), **Invert**.
- **Only in WoW** (on): the mouse only moves while WoW is in front.
- **Calibrate** if the mouse creeps by itself: lay the controller down for 2 seconds.
- If Steam Input also has gyro on for that pad, turn one of them off.

## Sync: one setup on a laptop and a handheld (from 3.12, Windows)

The game carries its own action bars between PCs, but everything Controller Forever saves (binds, wheels, loadouts, layout, settings) stays on each PC. **Sync** shares it through a folder both devices have, like one in OneDrive or Dropbox.

1. Put CF Voice on both devices and open **Sync**.
2. **OneDrive (easiest, it comes with Windows):** sign in with the same Microsoft account on both, then press **Use my OneDrive** on both. **Dropbox / Google Drive:** press **Choose** on both and pick the same folder inside it. Don't pick your WoW folder.
3. On the second device it asks which setup you want on both.

- **Before you switch devices:** log out or close WoW on the first one, then wait for the green dot on the other. A handheld that sleeps with WoW open may not have sent its changes yet.
- Your setup is saved when you log out, /reload or close WoW. The other device picks it up while its WoW is closed.
- It warns you when WoW is still open on the other device, and when a newer setup comes in while you play (close WoW to get it).
- The app has to be running (in the tray is fine), so turning Sync on also turns on Start with Windows.
- **Both devices changed?** It asks which one you want. It shows the date, size and characters of each, and warns you if one looks nearly empty.
- **Nothing is lost:** every setup a sync replaces is kept on that device (the last 30), and the one from before you turned Sync on is kept for good. **Earlier setups** puts any of them back. They're in `%APPDATA%\CFBackButtons\sync-backups`.
- **Different Controller Forever versions:** a setup from a newer version isn't loaded until you update the addon on that device too.
- Your layout comes along too, so buttons sit in the same spots on both screens.
- It only copies `ControllerForever.lua` for each WoW account, and only changes it while WoW is closed. The saves go to the folder you pick and nowhere else.

## App

The window has six pages on the left: **Voice**, **Chat**, **Back Buttons**, **Gyro Aim**, **Sync** and **App**. Hover a setting's name (or its ⓘ) for what it does.

- **Open with WoW:** the app waits in the tray and sleeps (mic, buttons and virtual controller off) until WoW is running. It wakes up when the game opens (on the taskbar, minimised) and goes back to the tray when the game closes. Turning it on also turns on Start with Windows: the app has to be running to see WoW start.
- **Controller brings WoW back** (Off to start): with Discord in front, push a stick or press a button and WoW comes to the front. Pick where from: Discord, Discord or a browser, or any window. A worn stick that leans by itself doesn't count, and neither do talk buttons and back buttons.
- **Start with Windows:** the app opens hidden in the tray (icons by the clock) when you sign in.
- **Close to the tray:** the window's X hides it and the app keeps working; click the tray icon to show it, right-click > Quit to close it.
- The **battery** of a DualSense / DualShock 4 (and wireless Xbox pads) shows at the top; the app tells you once when it's low.

## Back buttons (optional)

Open the **Back Buttons** page.

1. **Set Up Paddles**: press your paddles in turn - they become L4, R4, L5, R5 (F13 - F16). Or **+ Add Back Button** for one at a time (also the Xbox button, E1 - E4, G1 - G5).
2. In WoW: Controller Forever > Back Buttons > set them up and press each one.
3. Each back button's chip lights up while you hold it - check them before you go into WoW.

**Steam Input style extras (from 3.11).** Click the pencil on a back button to give it more:
- **Long press:** holding it past the **Long press after** time sends another key (its own back button slot in WoW, E1 for example).
- **Double press:** a quick second press sends another key (held while you hold that second press).
- **Toggle:** press once and its key stays held; press again to let go.
- **+ Two Together:** two back buttons pressed at the same time send a key of their own (a G1 for example).

With a long or double press set, a tap is sent when you let go (the app has to wait to see which it was). Every key the app sends is ONE key for ONE press: no turbo, no repeats, no strings of keys (Blizzard's rules). 12 keys in all (F13 - F24). Each extra key is set up in WoW like any back button: Controller Forever > Back Buttons, pick the slot shown (E1, G1...), and press it the same way (hold it for a long press, two quick presses for a double).

Back buttons follow your controller when it comes back over Bluetooth instead of USB (or the other way round).

**A back button as LT, RT, LT + LB, RT + RB... (from 3.11).** Click the pencil and pick **Acts as**. This works for paddles that come in as a key too (a Scuf through iCUE, for example). It needs the **virtual controller**: the app makes a virtual Xbox controller that copies your real one plus the paddles, and hides your real one from games while the app runs, so WoW sees one pad. Your real controller shows again when you close the app or press **Show my controller**.

The virtual controller needs two free drivers by Nefarius: **ViGEmBus** and **HidHide**. If they're missing, press **Install Drivers**: the app downloads them from Nefarius' GitHub, only runs them if Windows confirms they're signed by Nefarius, and Windows asks you to say Yes. You may need to restart Windows after.

- **The Xbox button:** add it like a back button and name it Xbox; in WoW: Controller Forever > Buttons > Xbox Button. If the Xbox Game Bar opens too: Windows Settings > Gaming > Xbox Game Bar, turn off opening it with the controller button.
- **"That came in as A"** (or another button): your controller copies that button on the back button inside the controller itself (many GameSir and 8BitDo pads do). Try the controller's other modes (XInput / DInput / Switch) or its own app.
- **Nothing comes in:** that back button isn't sent to Windows in this mode. Try another mode, or Steam Input (set the back button to F13 there).

## Privacy

- Speech is turned into text on your PC (CPU). Nothing you say is sent anywhere.
- The only internet use is downloading the speech model you pick, once (from Hugging Face, or this project's GitHub release for Fast WoW), into `%APPDATA%\CFBackButtons\models`, and looking for updates on GitHub.
- **Sync** is off until you turn it on. It saves your Controller Forever setup (character names included) in the folder you pick.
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
