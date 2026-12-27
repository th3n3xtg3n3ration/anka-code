# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
#
# Anka Code in a container: the project folder is mounted at /work, the settings at /home/anka/.anka.
# Build:  docker build -t anka-code .
# Run:    docker run --rm -it -v "$PWD:/work" -v anka-state:/home/anka/.anka anka-code
# No key is written into the image. Save a key once inside the container with `anka` and the volume keeps it.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ANKA_CONFIG_DIR=/home/anka/.anka

RUN useradd --create-home --uid 1000 anka
WORKDIR /opt/anka
COPY . /opt/anka
RUN pip install --no-cache-dir /opt/anka && rm -rf /opt/anka/build /opt/anka/*.egg-info

USER anka
WORKDIR /work
VOLUME ["/home/anka/.anka"]
ENTRYPOINT ["anka"]
