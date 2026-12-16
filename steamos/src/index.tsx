import {
  ButtonItem,
  DropdownItem,
  PanelSection,
  PanelSectionRow,
  ToggleField,
  staticClasses,
} from "@decky/ui";
import { callable, definePlugin, toaster } from "@decky/api";
import { useEffect, useState } from "react";

type Config = {
  enabled: boolean;
  combo: string[];
  channel: string;
  send: boolean;
  close: boolean;
  wow_words: boolean;
};
type Status = {
  state: string;
  message: string;
  heard: string;
  line: string;
  controller: boolean;
  config: Config;
  channels: [string, string][];
};
type Reply<T> = { result?: T; error?: string };

const getStatus = callable<[], Reply<Status>>("get_status");
const setConfig = callable<[key: string, value: unknown], Reply<boolean>>("set_config");
const startCapture = callable<[], Reply<boolean>>("start_capture");

const STATE_TEXT: Record<string, string> = {
  starting: "Starting...",
  downloading: "Downloading",
  loading: "Loading...",
  ready: "Ready",
  listening: "Listening...",
  thinking: "Turning it into text...",
  capture: "Waiting for your button...",
  error: "Problem",
};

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

function Content() {
  const { status, error, setStatus } = useStatus(500);
  const cfg = status?.config;

  const change = async (key: keyof Config, value: unknown) => {
    if (status) setStatus({ ...status, config: { ...status.config, [key]: value } as Config });
    await setConfig(key, value);
  };

  if (!status) {
    return (
      <PanelSection title="CF Voice">
        <PanelSectionRow>
          <div>{error || "Starting..."}</div>
        </PanelSectionRow>
      </PanelSection>
    );
  }

  const stateText = STATE_TEXT[status.state] || status.state;
  return (
    <>
      <PanelSection title="CF Voice">
        <PanelSectionRow>
          <ToggleField
            label="Voice chat"
            description="Hold your talk button, speak, let go - the words go into WoW chat."
            checked={!!cfg?.enabled}
            onChange={(v) => change("enabled", v)}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <div style={{ fontSize: "13px", lineHeight: "18px" }}>
            <b>{stateText}</b>
            {status.message ? <div style={{ opacity: 0.75 }}>{status.message}</div> : null}
            {!status.controller ? <div style={{ color: "#ffb05a" }}>Steam Deck controller not found</div> : null}
            {status.heard ? (
              <div style={{ marginTop: 6, color: "#6cbaff" }}>Heard: "{status.heard}"</div>
            ) : null}
          </div>
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Talk button">
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            description={"Now: " + (cfg?.combo?.length ? cfg.combo.join(" + ") : "none")}
            onClick={async () => {
              await startCapture();
              toaster.toast({ title: "CF Voice", body: "Close this menu, hold your talk button(s), then let go." });
            }}
          >
            Set talk button
          </ButtonItem>
        </PanelSectionRow>
        <PanelSectionRow>
          <DropdownItem
            label="Speaks to"
            rgOptions={status.channels.map(([data, label]) => ({ data, label }))}
            selectedOption={cfg?.channel}
            onChange={(o) => change("channel", o.data)}
          />
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Sending">
        <PanelSectionRow>
          <ToggleField
            label="Send it when I let go"
            description="Off: the line waits in chat until you press Enter."
            checked={!!cfg?.send}
            onChange={(v) => change("send", v)}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <ToggleField label="Close chat after sending" checked={!!cfg?.close} onChange={(v) => change("close", v)} />
        </PanelSectionRow>
        <PanelSectionRow>
          <ToggleField
            label="WoW words"
            description="Zones, spells, LFG / OOM... spelt the game's way."
            checked={!!cfg?.wow_words}
            onChange={(v) => change("wow_words", v)}
          />
        </PanelSectionRow>
      </PanelSection>

      <PanelSection>
        <PanelSectionRow>
          <div style={{ fontSize: "11px", opacity: 0.6 }}>
            Say the channel first: "party ready", "whisper on my way". Say "cancel" to throw a line away. Speech is
            turned into text on your Deck.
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
  return {
    name: "CF Voice",
    titleView: <div className={staticClasses.Title}>CF Voice</div>,
    content: <Content />,
    icon: <MicIcon />,
    alwaysRender: true,
  };
});
