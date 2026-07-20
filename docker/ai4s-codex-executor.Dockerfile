ARG BASE_IMAGE=pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime
FROM ${BASE_IMAGE}

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/tmp/huggingface \
    HUGGINGFACE_HUB_CACHE=/tmp/huggingface/hub \
    TRANSFORMERS_CACHE=/tmp/huggingface/transformers \
    TORCH_HOME=/tmp/torch \
    MPLCONFIGDIR=/tmp/matplotlib

SHELL ["/bin/bash", "-lc"]

RUN apt-get update && apt-get install -y --no-install-recommends \
    bash \
    build-essential \
    ca-certificates \
    curl \
    git \
    git-lfs \
    jq \
    less \
    libgomp1 \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender1 \
    nano \
    pkg-config \
    procps \
    ripgrep \
    unzip \
    wget \
    && rm -rf /var/lib/apt/lists/* \
    && git lfs install --system

RUN python -m pip install --upgrade pip setuptools wheel && \
    python -m pip install \
    accelerate \
    biopython \
    datasets \
    einops \
    huggingface_hub \
    ipykernel \
    jupyterlab \
    jsonschema \
    matplotlib \
    networkx \
    numpy \
    pandas \
    peft \
    pyarrow \
    python-dotenv \
    pyyaml \
    requests \
    safetensors \
    scikit-learn \
    scipy \
    seaborn \
    sentencepiece \
    tokenizers \
    tqdm \
    transformers \
    torchvision \
    torchaudio

COPY codex /usr/local/bin/codex

RUN chmod 0755 /usr/local/bin/codex && \
    mkdir -p \
    /workspace/project \
    /tmp/huggingface/hub \
    /tmp/huggingface/transformers \
    /tmp/matplotlib \
    /tmp/torch

WORKDIR /workspace/project

ENTRYPOINT ["/usr/local/bin/codex"]
