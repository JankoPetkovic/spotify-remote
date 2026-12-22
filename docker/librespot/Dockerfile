FROM rust:1-bookworm AS build
RUN apt-get update && apt-get install -y --no-install-recommends \
        libasound2-dev pkg-config git \
    && rm -rf /var/lib/apt/lists/*
RUN git clone --depth 50 https://github.com/librespot-org/librespot.git /src
WORKDIR /src
RUN cargo build --release --features alsa-backend -j 1

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
        libasound2 alsa-utils ca-certificates mosquitto-clients \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /src/target/release/librespot /usr/local/bin/librespot
COPY asound.conf /etc/asound.conf
COPY start.sh /start.sh
RUN sed -i 's/\r$//' /start.sh && chmod +x /start.sh

ENTRYPOINT ["/start.sh"]
