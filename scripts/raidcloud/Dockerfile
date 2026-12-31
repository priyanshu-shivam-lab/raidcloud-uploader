# Everything needed to work on RaidCloud Uploader, without installing uv, Rust
# or the Qt libraries on the computer. Use it through dev.sh.
FROM rust:1-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential git xvfb xauth dbus ca-certificates fonts-dejavu-core fonts-noto-color-emoji \
      libgl1 libegl1 libglib2.0-0 libdbus-1-3 libfontconfig1 libxkbcommon0 libxkbcommon-x11-0 \
      libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 \
      libxcb-shape0 libxcb-sync1 libxcb-xfixes0 libxcb-xinerama0 libxcb-xkb1 libcairo2 libnss3 \
  && rm -rf /var/lib/apt/lists/*
ENV HOME=/work UV_PROJECT_ENVIRONMENT=/work/venv UV_CACHE_DIR=/work/uv UV_PYTHON_INSTALL_DIR=/work/python \
    CARGO_HOME=/work/cargo CARGO_TARGET_DIR=/work/target UV_LINK_MODE=copy
RUN mkdir /work && chmod 777 /work
WORKDIR /src
