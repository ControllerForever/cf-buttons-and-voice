"""WoW Moonshine speech engine (12-15): decodes one finished line in a single pass.

Model: Moonshine Streaming medium (MIT, Useful Sensors) + a small WoW adapter
trained on 4.7 h of WoW chat lines. Folder: models/moonshine-wow, downloaded
once from this project's GitHub release (see MODEL_URL).

Uses the five ONNX graphs from `moonshine_voice.lora --export --graphs all`
(frontend, encoder, adapter, cross_kv, decoder_kv) plus tokenizer.json.
Only needs numpy, onnxruntime and tokenizers.
"""
import json
import os
import zipfile

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer


MODEL_URL = "https://github.com/ControllerForever/cf-buttons-and-voice/releases/download/model-moonshine-wow-1/moonshine-wow.zip"
MODEL_FILES = ("frontend.onnx", "encoder_quantized_activations.onnx", "adapter_quantized_activations.onnx",
               "cross_kv_quantized_activations.onnx", "decoder_kv_quantized_activations.onnx",
               "streaming_config.json", "tokenizer.json")


def model_ready(folder):
    return all(os.path.exists(os.path.join(folder, f)) for f in MODEL_FILES)


def download_model(folder, url=MODEL_URL, report=None):
    """Fetches the WoW model (about 300 MB, once) into `folder`."""
    import urllib.request
    os.makedirs(folder, exist_ok=True)
    part = os.path.join(folder, "download.zip.part")
    req = urllib.request.Request(url, headers={"User-Agent": "CF-Buttons-and-Voice"})
    with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got, last = 0, -1
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            pct = int(got * 100 / total) if total else -1
            if report and pct // 5 != last:
                last = pct // 5
                report("Speech engine: downloading the WoW model (%s)..." % ("%d%%" % pct if pct >= 0 else "%d MB" % (got >> 20)))
    with zipfile.ZipFile(part) as z:
        for n in z.namelist():
            name = os.path.basename(n)
            if name in MODEL_FILES:  # (only the files we know; no paths from the zip)
                with z.open(n) as src, open(os.path.join(folder, name), "wb") as dst:
                    dst.write(src.read())
    os.remove(part)
    if not model_ready(folder):
        raise RuntimeError("the WoW model download was incomplete")


def _pick(model_dir, name):
    # Prefer a compressed graph when one sits next to the float one.
    for cand in (f"{name}_quantized_activations.onnx", f"{name}_quantized_weights.onnx", f"{name}.onnx"):
        p = os.path.join(model_dir, cand)
        if os.path.exists(p):
            return p
    raise FileNotFoundError(os.path.join(model_dir, name + ".onnx"))


def trim_silence(audio, rate=16000, pad=0.25, floor=0.02):
    """(Off by default: tried 12-15, it cost accuracy.) Cuts the quiet before and after the words (pre-roll, a key held after
    speaking): 20 ms frames under `floor` x the loudest frame's level count as quiet."""
    n = int(rate * 0.02)
    if audio.size < n * 3:
        return audio
    frames = audio[: audio.size // n * n].reshape(-1, n)
    level = np.sqrt((frames ** 2).mean(axis=1))
    loud = np.nonzero(level > max(level.max() * floor, 1e-4))[0]
    if loud.size == 0:
        return audio[:0]
    keep = int(pad / 0.02)
    a, b = max(loud[0] - keep, 0), min(loud[-1] + 1 + keep, len(level))
    return audio[a * n: b * n]


def _log_softmax(x):
    x = x.astype(np.float64)
    x = x - x.max()
    return x - np.log(np.exp(x).sum())


class WholeLine:
    def __init__(self, model_dir, tokenizer_json=None, threads=None, float_only=False):
        cfg = json.load(open(os.path.join(model_dir, "streaming_config.json"), encoding="utf-8"))
        self.cfg = cfg
        self.bos, self.eos = cfg["bos_id"], cfg["eos_id"]
        self.depth, self.heads, self.head_dim = cfg["depth"], cfg["nheads"], cfg["head_dim"]
        so = ort.SessionOptions()
        if threads:
            so.intra_op_num_threads = threads
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        pv = ["CPUExecutionProvider"]

        def load(name):
            p = os.path.join(model_dir, name + ".onnx") if float_only else _pick(model_dir, name)
            return ort.InferenceSession(p, so, providers=pv)

        self.front = load("frontend")
        self.enc = load("encoder")
        self.adapt = load("adapter")
        self.xkv = load("cross_kv")
        self.dec = load("decoder_kv")
        self.shapes = cfg["frontend_state_shapes"]
        tj = tokenizer_json or os.path.join(model_dir, "tokenizer.json")
        self.tok = Tokenizer.from_file(tj)

    def transcribe(self, audio, sample_rate=16000, max_tokens=None, tail_pad=0.0, trim=False):
        audio = np.asarray(audio, dtype=np.float32).reshape(-1)
        if trim:
            audio = trim_silence(audio, sample_rate)
        if audio.size < 1600 or float(np.sqrt(np.mean(audio * audio))) < 1e-4:
            return ""  # (too short, or dead silence: the model would guess a word)
        audio = audio.reshape(1, -1)
        if sample_rate != 16000:
            raise ValueError("16 kHz audio only")
        if tail_pad:
            audio = np.concatenate([audio, np.zeros((1, int(16000 * tail_pad)), np.float32)], 1)
        st = {k: np.zeros(v, dtype=np.int64 if k in ("sample_len", "frame_count") else np.float32)
              for k, v in self.shapes.items()}
        feats = self.front.run(["features"], {"audio_chunk": audio, **st})[0]
        if feats.shape[1] == 0:
            return ""
        enc = self.enc.run(None, {"features": feats})[0]
        mem = self.adapt.run(None, {"encoded": enc, "pos_offset": np.zeros(1, np.int64)})[0]
        kx, vx = self.xkv.run(None, {"memory": mem})
        self.heard = None  # (for fit: the sound, the first step and how sure the words were)
        ks = np.zeros((self.depth, 1, self.heads, 0, self.head_dim), np.float32)
        vs = ks
        token = np.array([[self.bos]], np.int64)
        if max_tokens is None:
            max_tokens = int(audio.shape[1] / 16000 * 8) + 10
        out, sure, first = [], 0.0, None
        for _ in range(max_tokens):
            logits, ks, vs, kx, vx = self.dec.run(None, {
                "token": token, "k_self": ks, "v_self": vs, "out_k_cross": kx, "out_v_cross": vx})
            nxt = int(np.argmax(logits[0, -1]))
            odds = _log_softmax(logits[0, -1])
            sure += float(odds[nxt])
            if first is None:
                first = (odds, ks, vs, kx, vx)
            if nxt == self.eos:
                break
            out.append(nxt)
            token = np.array([[nxt]], np.int64)
        self.heard = first and (first, sure)
        return self.tok.decode(out, skip_special_tokens=True).strip()

    def fit(self, meant, within, lead=1.0):
        """(3.15.1) meant = {name: (ways to say it)}, within = {name: limit}. Which name the last line may have been: one word alone tells the model
        little, and it wrote "Smash" or "Sculpt" for "Skull". The best one, when it fits the sound nearly
        as well as what was written (within) and clearly better than the next (lead); or None.
        (measured 12-24: marks 256 of 270 instead of 213, whole chat words 0 of 152 taken)"""
        if not self.heard:
            return None
        (odds, ks, vs, kx, vx), sure = self.heard
        steps, scores, far = {(): (odds, ks, vs)}, {}, sure - max(within.values()) - lead
        for name, phrase in [(name, p) for name, ways in meant.items() for p in ways]:
            score, before = 0.0, ()
            for token in self.tok.encode(phrase, add_special_tokens=False).ids + [self.eos]:
                odds, ks, vs = steps[before]
                score += float(odds[token])
                if token == self.eos or score < far:  # (can't win or come close any more)
                    break
                before += (token,)
                if before not in steps:
                    logits, ks, vs, _, _ = self.dec.run(None, {
                        "token": np.array([[token]], np.int64), "k_self": ks, "v_self": vs, "out_k_cross": kx, "out_v_cross": vx})
                    steps[before] = (_log_softmax(logits[0, -1]), ks, vs)
            scores[name] = max(score, scores.get(name, -1e9))
        best, near = (sorted(((s, n) for n, s in scores.items()), reverse=True) + [(-1e9, None)])[:2]
        return best[1] if best[1] is not None and best[0] >= sure - within[best[1]] and best[0] - near[0] >= lead else None
