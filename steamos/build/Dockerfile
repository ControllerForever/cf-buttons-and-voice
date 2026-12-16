# CF Voice backend runtime for SteamOS, built on Valve's holo (SteamOS) base image
# so the native parts match SteamOS. Output: /out (becomes the plugin's bin/).
FROM ghcr.io/steamdeckhomebrew/holo-base:latest

RUN pacman -Sydd --noconfirm --dbpath /var/lib/pacman alsa-lib cmake cppdap libuv rhash git \
    && cmake --version

# PortAudio with ALSA only (reaches PipeWire through its ALSA device); no JACK
# (its callbacks crashed while Decky replaced a plugin - Decktation's notes).
RUN git clone --depth 1 --branch v19.7.0 https://github.com/PortAudio/portaudio.git /pa-src \
    && cmake -S /pa-src -B /pa-build -DCMAKE_BUILD_TYPE=Release -DCMAKE_POLICY_VERSION_MINIMUM=3.5 \
        -DPA_BUILD_SHARED=ON -DPA_BUILD_STATIC=OFF -DPA_USE_ALSA=ON -DPA_USE_JACK=OFF \
        -DPA_BUILD_EXAMPLES=OFF -DPA_BUILD_TESTS=OFF \
    && cmake --build /pa-build -j4

# The plugin's own Python 3.11 (python-build-standalone, pinned + checked)
ARG PY_URL=https://github.com/astral-sh/python-build-standalone/releases/download/20261013/cpython-3.11.17%2B20261013-x86_64-unknown-linux-gnu-install_only.tar.gz
ARG PY_SHA=846bf682e2b67393f2affa5e5c0994e446abc3a7cc5bb699890c36346823644c
RUN curl -fsSL -o /py.tgz "$PY_URL" && echo "$PY_SHA  /py.tgz" | sha256sum -c - \
    && mkdir /py && tar xzf /py.tgz -C /py

COPY requirements.txt /requirements.txt
COPY assemble.sh /assemble.sh
RUN bash /assemble.sh
