# Credits

CF Buttons and Voice is written from scratch for Controller Forever. The idea of push-to-talk dictation came from Handy; no Handy code is used.

## Speech models
| Model | By | License |
|---|---|---|
| Moonshine Streaming medium (base of the Fast WoW engine) | Useful Sensors / Moonshine AI | MIT |
| Fast WoW adapter (our small add-on to Moonshine, trained on WoW chat lines) | Controller Forever | MIT |
| Whisper tiny / base / small English (through faster-whisper) | OpenAI | MIT |
| Parakeet TDT 0.6B v3 (through onnx-asr) | NVIDIA | CC-BY-4.0 |
| Canary 1B v2 (through onnx-asr) | NVIDIA | CC-BY-4.0 |
| GigaAM v3 (Russian, through onnx-asr) | Salute Devices | MIT |
| Moonshine Japanese / Chinese | Moonshine AI | Moonshine Community License (free under $1M yearly revenue) |

The Fast WoW adapter was trained on synthetic speech of WoW chat lines (made with ElevenLabs voices) plus Moonshine's general English replay set (`moonshine-ai/yodas-en-replay`), using Moonshine's own LoRA tools. The training audio is not included here.

## Libraries in the app
| Library | License |
|---|---|
| pygame / SDL (controller reading) | LGPL-2.1 / zlib |
| hidapi (cython-hidapi) | BSD |
| sounddevice / PortAudio (microphone) | MIT |
| NumPy | BSD |
| faster-whisper, CTranslate2 | MIT |
| onnx-asr | MIT |
| ONNX Runtime | MIT |
| Hugging Face tokenizers | Apache-2.0 |
| Pillow | MIT-CMU (HPND) |
| PyInstaller (packaging) | GPL with bootloader exception |

World of Warcraft is a trademark of Blizzard Entertainment. This project is not made or endorsed by Blizzard.
