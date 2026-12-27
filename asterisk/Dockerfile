FROM python:3.11-slim-bookworm AS scenarios
WORKDIR /build
COPY whisper/scenarios.py asterisk/render_scenarios.py ./
COPY scenarios/ ./scenarios/
RUN python3 render_scenarios.py ./scenarios /out

FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive
RUN printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d \
    && chmod +x /usr/sbin/policy-rc.d \
    && apt-get update \
    && apt-get install -y --no-install-recommends asterisk gettext-base ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY asterisk/config/ /etc/asterisk/
COPY asterisk/sounds/*.wav /usr/share/asterisk/sounds/fcr/
COPY --from=scenarios /out/extensions-scenarios.conf /etc/asterisk/extensions-scenarios.conf
COPY --from=scenarios /out/sounds/scenarios/ /usr/share/asterisk/sounds/fcr/scenarios/
COPY asterisk/templates/ /opt/asterisk-templates/
COPY asterisk/entrypoint.sh /usr/local/bin/asterisk-entrypoint
RUN sed -i 's/\r$//' /usr/local/bin/asterisk-entrypoint && chmod +x /usr/local/bin/asterisk-entrypoint

EXPOSE 5060/udp 8088/tcp 10000-10019/udp
ENTRYPOINT ["/usr/local/bin/asterisk-entrypoint"]
