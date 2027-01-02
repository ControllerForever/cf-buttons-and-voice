"""Builds CFButtonsAndVoice.exe here, next to the sources (one file, no console). Tests first.

    python build.py [out folder]   (default: this folder)"""
import subprocess, sys, os
here = os.path.dirname(os.path.abspath(__file__))
ok = subprocess.call([sys.executable, "-m", "unittest", "-q", "test_core", "test_binds", "test_sync", "test_phone", "test_web"], cwd=here) == 0
if not ok:
    sys.exit("tests failed: no build")
sys.exit(subprocess.call([sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed",
                          "--name", "CFButtonsAndVoice", "--distpath", sys.argv[1] if len(sys.argv) > 1 else ".",
                          # (the speech engine, its data and the microphone library)
                          "--collect-all", "ctranslate2", "--collect-data", "faster_whisper",
                          "--collect-all", "sounddevice", "--collect-binaries", "_sounddevice_data",
                          "--hidden-import", "cf_voice", "--hidden-import", "cf_text", "--hidden-import", "cf_commands", "--hidden-import", "cf_update", "--hidden-import", "cf_binds", "--hidden-import", "cf_tray", "--hidden-import", "cf_gyro", "--hidden-import", "cf_mirror", "--hidden-import", "cf_hide", "--hidden-import", "cf_hush", "--hidden-import", "cf_drivers", "--hidden-import", "cf_wowwatch", "--hidden-import", "cf_return", "--collect-all", "vgamepad", "--hidden-import", "cf_hid", "--hidden-import", "cf_moonwow", "--hidden-import", "cf_strip", "--hidden-import", "cf_ui", "--hidden-import", "cf_sync", "--hidden-import", "cf_langpick", "--hidden-import", "cf_keyhook", "--hidden-import", "cf_phone", "--hidden-import", "cf_web", "--hidden-import", "cf_webpage",
                          # (WoW words: the game's vocabulary and the plain-English list it leaves alone)
                          "--hidden-import", "wow_vocab", "--hidden-import", "wow_english", "--collect-all", "hid",
                          # (Parakeet: onnx-asr on onnxruntime)
                          "--collect-all", "onnx_asr", "--collect-all", "onnxruntime",
                          # (12-15: Fast WoW = Moonshine on onnxruntime + its tokenizer)
                          "--collect-all", "tokenizers",
                          # (12-16: Japanese / Chinese Moonshine - its engine library and DLL)
                          "--collect-all", "moonshine_voice",
                          "cf_backbuttons.py"], cwd=here))
