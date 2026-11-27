# Slicing xApp image.
# Base: the python_xapp_runner image built by upstream/oran-sc-ric/docker-compose.yml
# (python:3.8-slim + RMR 4.9.4 + O-RAN SC ricxappframe, i-release). So the xapp
# package must stay Python 3.8 compatible (CI checks this).
#
# Build context = repo root (see xapp/docker-compose.override.yml).
ARG BASE_IMAGE=python_xapp_runner:i-release
FROM ${BASE_IMAGE}

RUN pip install --no-cache-dir "pyyaml>=6.0"

WORKDIR /opt/slicing
# Upstream xApp helper library (AGPL-3.0, oran-sc-ric): xAppBase, E2SM-KPM/RC/CCC modules.
COPY upstream/oran-sc-ric/xApps/python/lib ./lib
# Our code.
COPY xapp ./xapp

ENV PYTHONPATH=/opt/slicing \
    XAPP_CONFIG=/opt/slicing/config/xapp.yaml \
    XAPP_OUT_DIR=/opt/slicing/out
# RMR data port 4560 (routes.rtg sends RIC_INDICATION + RIC_CONTROL_ACK there), HTTP 8090.
EXPOSE 4560 8090
ENTRYPOINT ["python3", "-m", "xapp.main"]
