import {
  ButtonItem,
  DropdownItem,
  PanelSection,
  PanelSectionRow,
  TextField,
  ToggleField,
  staticClasses,
} from "@decky/ui";
import { addEventListener, callable, definePlugin, removeEventListener, toaster } from "@decky/api";
import { useEffect, useState } from "react";

// The same settings as the Windows app (CF Buttons and Voice); both update together.
type TalkButton = { combo: string[]; channel: string };
type Config = {
  enabled: boolean;
  buttons: TalkButton[];
  language: string;
  engine: string;
  open_chat: boolean;
  send: boolean;
  close: boolean;
  toggle: boolean;
  grace: number;
  always: boolean;
  volume: string;
  overlay: boolean;
  wow_words: boolean;
  custom_words: string[];
  mic: string;
  style: string;
  digits: boolean;
  marks: boolean;
  swaps: string[];
  commands: boolean;
  own_commands: string[];
  send_commands: boolean;
  translate: string;
  wow_only: boolean;
  letters: boolean;
};
type Status = {
  state: string;
  message: string;
  heard: string;
  line: string;
  controllers: string[];
  config: Config;
  version: string;
  channels: [string, string][];
  languages: [string, string, string][];
  engines: [string, string][];
  best: string;
  graces: number[];
  volumes: [string, string][];
  mics: string[];
  engine_now: string;
  update: { latest: string; url: string } | null;
  styles: [string, string, string][];
  targets: [string, string][];
  engine_used: string;
  phone: Phone | null;
};
type Phone = {
  phones: { id: string; name: string; on: boolean; web?: boolean }[];
  pairing: { on: boolean; digits: string | null; name: string | null; end: string | null; said?: string | null };
  apple?: boolean;
  qr: string[] | null;
};
type Reply<T> = { result?: T; error?: string };

const getStatus = callable<[], Reply<Status>>("get_status");
const setConfig = callable<[key: string, value: unknown], Reply<boolean>>("set_config");
const startCapture = callable<[index: number | null], Reply<boolean>>("start_capture");
const setButton = callable<[index: number, channel: string], Reply<boolean>>("set_button");
const removeButton = callable<[index: number], Reply<boolean>>("remove_button");
const micTest = callable<[], Reply<boolean>>("mic_test");
const tryIt = callable<[], Reply<boolean>>("try_it");
const phoneDo = callable<[what: string, value: unknown], Reply<string | null>>("phone_do");
const checkUpdate = callable<[], Reply<{ latest: string; url: string } | null>>("check_update");

// (3.10, roldion: "an auto update feature on Decky") the loader's own install
// prompt, as Developer > Install Plugin from URL uses it; "dev" = read the name
// from the zip's plugin.json, install type 2 = update.
async function installUpdate(url: string, latest: string) {
  const backend = (window as any).DeckyBackend;
  try {
    if (!backend?.call) throw new Error("no loader API");
    await backend.call("utilities/install_plugin", url, "CF Voice", "dev", "", 2);
  } catch (e) {
    toaster.toast({
      title: `CF Voice ${latest}`,
      body: "Decky > Developer > Install Plugin from URL, paste the cf-voice.zip link from #applications.",
    });
  }
}

const STATE_TEXT: Record<string, string> = {
  starting: "Starting...",
  loading: "Getting the speech engine ready...",
  ready: "Ready",
  listening: "Listening...",
  thinking: "Turning it into text...",
  capture: "Waiting for your button...",
  error: "Problem",
};
const STATE_COLOR: Record<string, string> = {
  ready: "#5fd38d",
  listening: "#6cbaff",
  thinking: "#d9b25a",
  error: "#ff6b5b",
};

// (3.17) An Android phone as microphone and buttons, the same as on Windows.
function PhoneSection({ phone }: { phone: Phone }) {
  const [address, setAddress] = useState<string>("");
  const [wrong, setWrong] = useState<string>("");
  const [saidYes, setSaidYes] = useState<string | null>(null);
  const now = phone.pairing;
  const text = { fontSize: "13px", lineHeight: "18px" };
  if (now.digits)
    return (
      <PanelSection title="Phone">
        <PanelSectionRow>
          <div style={{ textAlign: "center" }}>
            <div style={text}>Does {now.name} show the same number?</div>
            <div style={{ fontSize: "34px", lineHeight: "50px", fontWeight: 600, color: "#d9b25a" }}>
              {now.digits.slice(0, 3)} {now.digits.slice(3)}
            </div>
            {saidYes === now.digits ? <div style={text}>Now press Yes on your phone too</div> : null}
          </div>
        </PanelSectionRow>
        {saidYes === now.digits ? null : (
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              onClick={() => {
                setSaidYes(now.digits);
                phoneDo("answer", true);
              }}
            >
              Yes, connect it
            </ButtonItem>
          </PanelSectionRow>
        )}
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={() => phoneDo("answer", false)}>
            No
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>
    );
  if (now.on && phone.qr)
    return (
      <PanelSection title="Phone">
        <PanelSectionRow>
          <div style={text}>
            <svg
              viewBox={`-4 -4 ${phone.qr.length + 8} ${phone.qr.length + 8}`}
              width="180"
              height="180"
              shapeRendering="crispEdges"
              style={{ background: "#fff", display: "block", margin: "4px auto 10px" }}
            >
              <path
                fill="#0b0e14"
                d={phone.qr.map((row, y) => [...row].map((dot, x) => (dot === "1" ? `M${x} ${y}h1v1h-1z` : "")).join("")).join("")}
              />
            </svg>
            {phone.apple
              ? "Point your iPhone's camera at this and tap the link, on the same Wi-Fi. In Safari, tap Share, then Add to Home Screen. This code is only for you."
              : "Point your phone's camera at this to get the app (Android). Then open CF Voice on the phone: it finds your Deck by itself, on the same Wi-Fi."}
          </div>
        </PanelSectionRow>
        {phone.apple ? null : (
        <PanelSectionRow>
          <TextField
            label="Doesn't show up?"
            description={wrong || now.said || "The address your phone shows"}
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            onBlur={async () => {
              if (address.trim()) setWrong((await phoneDo("call", address)).result || "");
            }}
          />
        </PanelSectionRow>
        )}
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={() => phoneDo("pair", false)}>
            Stop looking
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>
    );
  return (
    <PanelSection title="Phone">
      {phone.phones.map((p) => (
        <PanelSectionRow key={p.id}>
          <ButtonItem
            label={p.name}
            description={p.on ? "Connected" : p.web ? "Open its page and it connects by itself" : "Open CF Voice on it and it connects by itself"}
            onClick={() => phoneDo("forget", p.id)}
          >
            Remove
          </ButtonItem>
        </PanelSectionRow>
      ))}
      <PanelSectionRow>
        <ButtonItem
          layout="below"
          description={phone.phones.length ? undefined : "Talk and press buttons from your phone."}
          onClick={() => {
            setWrong("");
            phoneDo("pair", true);
          }}
        >
          {phone.phones.length ? "Connect another Android phone" : "Connect an Android phone"}
        </ButtonItem>
      </PanelSectionRow>
      <PanelSectionRow>
        <ButtonItem
          layout="below"
          description={wrong || undefined}
          onClick={async () => setWrong((await phoneDo("web", true)).result || "")}
        >
          Connect an iPhone or iPad
        </ButtonItem>
      </PanelSectionRow>
    </PanelSection>
  );
}

function useStatus(ms: number) {
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState<string>("");
  useEffect(() => {
    let live = true;
    const tick = async () => {
      try {
        const r = await getStatus();
        if (!live) return;
        if (r.result) {
          setStatus(r.result);
          setError("");
        } else setError(r.error || "No answer from the voice worker");
      } catch (e) {
        if (live) setError(String(e));
      }
    };
    tick();
    const t = setInterval(tick, ms);
    return () => {
      live = false;
      clearInterval(t);
    };
  }, [ms]);
  return { status, error, setStatus };
}

const small = { fontSize: "11px", opacity: 0.65, lineHeight: "15px" };

function Content() {
  const { status, error, setStatus } = useStatus(500);
  const [words, setWords] = useState<string | null>(null);
  const [swaps, setSwaps] = useState<string | null>(null);
  const [own, setOwn] = useState<string | null>(null);
  // (opening the panel asks GitHub for a newer version too, besides every 6 h)
  useEffect(() => {
    checkUpdate().catch(() => undefined);
  }, []);
  const cfg = status?.config;

  const change = async (key: keyof Config, value: unknown) => {
    if (status) setStatus({ ...status, config: { ...status.config, [key]: value } as Config });
    await setConfig(key, value);
  };
  const capture = async (index: number | null) => {
    await startCapture(index);
    toaster.toast({ title: "CF Voice", body: "Close this menu, hold your talk button(s) for a second, then let go." });
  };

  if (!status || !cfg) {
    return (
      <PanelSection title="CF Voice">
        <PanelSectionRow>
          <div>{error || "Starting..."}</div>
        </PanelSectionRow>
      </PanelSection>
    );
  }

  const langName = status.languages.find((l) => l[0] === cfg.language)?.[1] || cfg.language;
  return (
    <>
      <PanelSection title={"CF Voice " + status.version}>
        {status.update ? (
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              description="Your settings stay. Decky asks you to confirm."
              onClick={() => installUpdate(status.update!.url, status.update!.latest)}
            >
              Update to {status.update.latest}
            </ButtonItem>
          </PanelSectionRow>
        ) : null}
        <PanelSectionRow>
          <ToggleField
            label="Voice chat"
            description={
              cfg.toggle
                ? "Press your talk button, speak, press it again - the words go into WoW chat."
                : "Hold your talk button, speak, let go - the words go into WoW chat."
            }
            checked={!!cfg.enabled}
            onChange={(v) => change("enabled", v)}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <div style={{ fontSize: "13px", lineHeight: "18px" }}>
            <b style={{ color: STATE_COLOR[status.state] || undefined }}>{STATE_TEXT[status.state] || status.state}</b>
            {status.message ? <div style={{ opacity: 0.75 }}>{status.message}</div> : null}
            {status.controllers.length ? (
              <div style={{ opacity: 0.75 }}>Controllers: {status.controllers.join(", ")}</div>
            ) : (
              <div style={{ color: "#ffb05a" }}>No controller found</div>
            )}
            {status.heard ? <div style={{ marginTop: 6, color: "#6cbaff" }}>Heard: "{status.heard}"</div> : null}
          </div>
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Language">
        <PanelSectionRow>
          <DropdownItem
            label="I speak"
            rgOptions={status.languages.map(([data, name, hello]) => ({ data, label: `${name}  ·  ${hello}` }))}
            selectedOption={cfg.language}
            onChange={(o) => change("language", o.data)}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <DropdownItem
            label="Speech engine"
            description="Best first. Times were measured on a PC: a Deck takes a bit longer."
            rgOptions={status.engines.map(([data, label]) => ({ data, label }))}
            selectedOption={cfg.engine}
            onChange={(o) => change("engine", o.data)}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <DropdownItem
            label="Type it in"
            description={
              cfg.translate
                ? `Live translation: you speak ${langName}, it's typed in ${status.targets.find((t) => t[0] === cfg.translate)?.[1] || cfg.translate}.`
                : "Live translation: say it in your language, typed in another."
            }
            rgOptions={[{ data: "", label: "Same as I speak" }, ...status.targets.map(([data, label]) => ({ data, label }))]}
            selectedOption={cfg.translate || ""}
            onChange={(o) => change("translate", o.data)}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem layout="below" description={`Say something in ${langName} and see what it hears.`} onClick={() => tryIt()}>
            Try it
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Talk buttons">
        {cfg.buttons.map((b, i) => (
          <div key={i}>
            <PanelSectionRow>
              <DropdownItem
                label={b.combo.join(" + ") || "(no button)"}
                description="Speaks to"
                rgOptions={status.channels.map(([data, label]) => ({ data, label }))}
                selectedOption={b.channel}
                onChange={async (o) => {
                  const buttons = cfg.buttons.map((x, k) => (k === i ? { ...x, channel: o.data } : x));
                  setStatus({ ...status, config: { ...cfg, buttons } });
                  await setButton(i, o.data);
                }}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <ButtonItem layout="inline" label="" onClick={() => capture(i)}>
                Change button
              </ButtonItem>
            </PanelSectionRow>
            <PanelSectionRow>
              <ButtonItem layout="inline" label="" onClick={() => removeButton(i)}>
                Remove
              </ButtonItem>
            </PanelSectionRow>
          </div>
        ))}
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            description="A back button (L4 / R4 / L5 / R5) or a combo like L1 + R1 (LB + RB on an Xbox controller). Pick one the game doesn't use."
            onClick={() => capture(null)}
          >
            + Add talk button
          </ButtonItem>
        </PanelSectionRow>
        <PanelSectionRow>
          <ToggleField
            label="Press once to start, again to stop"
            description="No holding while you speak. B cancels."
            checked={!!cfg.toggle}
            onChange={(v) => change("toggle", v)}
          />
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Sending">
        <PanelSectionRow>
          <ToggleField label="Open chat when I press it" checked={!!cfg.open_chat} onChange={(v) => change("open_chat", v)} />
        </PanelSectionRow>
        <PanelSectionRow>
          <ToggleField
            label="Send it when I let go"
            description="Off: the line waits in chat. Tap your talk button to send it, hold it (or press B) to delete it."
            checked={!!cfg.send}
            onChange={(v) => change("send", v)}
          />
        </PanelSectionRow>
        {cfg.send ? (
          <>
            <PanelSectionRow>
              <DropdownItem
                label="Wait before sending"
                description="Tap your talk button in that time to throw the line away."
                rgOptions={status.graces.map((g) => ({ data: g, label: `${g} s` }))}
                selectedOption={cfg.grace}
                onChange={(o) => change("grace", o.data)}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <ToggleField label="Close chat after sending" description="WoW can leave chat open, and your camera stick does nothing until it closes." checked={!!cfg.close} onChange={(v) => change("close", v)} />
            </PanelSectionRow>
          </>
        ) : null}
        <PanelSectionRow>
          <ToggleField
            label="Only type into WoW"
            description="Discord, a browser or any other window gets nothing."
            checked={!!cfg.wow_only}
            onChange={(v) => change("wow_only", v)}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <ToggleField
            label="Type the letters instead of pasting"
            description="For a PC you stream to this Deck (Moonlight). A little slower."
            checked={!!cfg.letters}
            onChange={(v) => change("letters", v)}
          />
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Listening">
        <PanelSectionRow>
          <ToggleField
            label="Always listening"
            description="Wired / USB mic: catches the first word."
            checked={!!cfg.always}
            onChange={(v) => change("always", v)}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <DropdownItem
            label="Beep volume"
            description="The sound when it starts listening and when your words are in."
            rgOptions={status.volumes.map(([data, label]) => ({ data, label }))}
            selectedOption={cfg.volume}
            onChange={(o) => change("volume", o.data)}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <ToggleField
            label="Show the words on screen"
            description="A Steam notification with each line."
            checked={!!cfg.overlay}
            onChange={(v) => change("overlay", v)}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <DropdownItem
            label="Microphone"
            rgOptions={[{ data: "", label: "System default" }, ...status.mics.map((m) => ({ data: m, label: m }))]}
            selectedOption={cfg.mic || ""}
            onChange={(o) => change("mic", o.data)}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem layout="below" description="Records 3 s and says how loud it came in." onClick={() => micTest()}>
            Test microphone
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Writing">
        <PanelSectionRow>
          <DropdownItem
            label="Text style"
            description={(status.styles.find((x) => x[0] === cfg.style) || ["", "", ""])[2]}
            rgOptions={status.styles.map(([data, label]) => ({ data, label }))}
            selectedOption={cfg.style || "normal"}
            onChange={(o) => change("style", o.data)}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <ToggleField
            label="Numbers as digits"
            description={'"pull in ten" is typed "pull in 10".'}
            checked={!!cfg.digits}
            onChange={(v) => change("digits", v)}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <ToggleField
            label="Spoken punctuation"
            description={'Say "question mark", "exclamation mark" or "comma" (English).'}
            checked={!!cfg.marks}
            onChange={(v) => change("marks", v)}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <TextField
            label="Word swaps"
            description="What it hears = what it types, commas between: them = dem, you = ya"
            value={swaps ?? (cfg.swaps || []).join(", ")}
            onChange={(e) => setSwaps(e.target.value)}
            onBlur={() => {
              if (swaps === null) return;
              change(
                "swaps",
                swaps.split(",").map((w) => w.trim()).filter((w) => w),
              );
              setSwaps(null);
            }}
          />
        </PanelSectionRow>
      </PanelSection>

      {status.phone ? <PhoneSection phone={status.phone} /> : null}

      <PanelSection title="Voice commands">
        <PanelSectionRow>
          <ToggleField
            label="Voice commands"
            description={'By itself: "invite", "trade", "ready check", "emote wave", "bags", "map"... "Say invite" types the word (English).'}
            checked={!!cfg.commands}
            onChange={(v) => change("commands", v)}
          />
        </PanelSectionRow>
        {cfg.commands ? (
          <PanelSectionRow>
            <ToggleField
              label="Send commands right away"
              description="Invite, mark skull or wave don't wait for your tap. Normal lines still do."
              checked={!!cfg.send_commands}
              onChange={(v) => change("send_commands", v)}
            />
          </PanelSectionRow>
        ) : null}
        {cfg.commands ? (
          <PanelSectionRow>
            <TextField
              label="My commands"
              description="What you say = what WoW gets, ; between: mount up = /cast Pinto; pulling = /y Pulling!"
              value={own ?? (cfg.own_commands || []).join("; ")}
              onChange={(e) => setOwn(e.target.value)}
              onBlur={() => {
                if (own === null) return;
                change(
                  "own_commands",
                  own.split(";").map((w) => w.trim()).filter((w) => w),
                );
                setOwn(null);
              }}
            />
          </PanelSectionRow>
        ) : null}
      </PanelSection>

      <PanelSection title="Words">
        <PanelSectionRow>
          <ToggleField
            label="WoW words"
            description="Zones, spells, LFG / OOM... spelt the game's way."
            checked={!!cfg.wow_words}
            onChange={(v) => change("wow_words", v)}
          />
        </PanelSectionRow>
        {cfg.wow_words ? (
          <PanelSectionRow>
            <TextField
              label="Your own words"
              description="Your characters, guild, friends - commas between."
              value={words ?? (cfg.custom_words || []).join(", ")}
              onChange={(e) => setWords(e.target.value)}
              onBlur={() => {
                if (words === null) return;
                change(
                  "custom_words",
                  words.split(",").map((w) => w.trim()).filter((w) => w),
                );
                setWords(null);
              }}
            />
          </PanelSectionRow>
        ) : null}
      </PanelSection>

      <PanelSection>
        <PanelSectionRow>
          <div style={small}>
            Say the channel first: "party ready", "whisper on my way". Say "cancel" to throw a line away. Speech is turned
            into text on your Deck - nothing you say leaves it.
          </div>
        </PanelSectionRow>
      </PanelSection>
      {error ? <div style={{ color: "#ff6b5b", fontSize: 11 }}>{error}</div> : null}
    </>
  );
}

function MicIcon() {
  return (
    <svg width="1em" height="1em" viewBox="0 0 24 24" fill="currentColor">
      <path d="M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2z" />
    </svg>
  );
}

export default definePlugin(() => {
  // (lines typed and a new language ready show as Steam notifications, also with the menu closed)
  const onLine = addEventListener<[string]>("cfv_line", (text) => {
    toaster.toast({ title: "CF Voice", body: text });
  });
  const onLang = addEventListener<[string, string, string]>("cfv_lang", (name, hello, sample) => {
    toaster.toast({ title: `${hello}! ${name} is ready`, body: sample ? `Try: "${sample}"` : "Hold your talk button and speak." });
  });
  return {
    name: "CF Voice",
    titleView: <div className={staticClasses.Title}>CF Voice</div>,
    content: <Content />,
    icon: <MicIcon />,
    alwaysRender: true,
    onDismount() {
      removeEventListener("cfv_line", onLine);
      removeEventListener("cfv_lang", onLang);
    },
  };
});
