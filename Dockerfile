# Claude Code用エージェントイメージ
# Node.js + Swift (Linux) 対応
#
# Note: このイメージはNode.jsタスクの実行に最適化されています。
# Swiftのコンパイルは可能ですが、XcodeやiOSシミュレータは利用できません。
# SwiftUIやiOS関連のタスクはローカル（macOS）で実行してください。

FROM ubuntu:24.04

# 環境変数
ENV DEBIAN_FRONTEND=noninteractive
ENV LANG=C.UTF-8
ENV LC_ALL=C.UTF-8

# 基本ツールのインストール
RUN apt-get update && apt-get install -y \
    curl \
    wget \
    git \
    jq \
    unzip \
    ca-certificates \
    gnupg \
    && rm -rf /var/lib/apt/lists/*

# Node.js 20のインストール
RUN curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y nodejs \
    && rm -rf /var/lib/apt/lists/*

# Swift のインストール（Linux版）
# Note: SwiftUIやXcode関連の機能は利用できません
RUN apt-get update && apt-get install -y \
    binutils \
    libc6-dev \
    libcurl4-openssl-dev \
    libedit2 \
    libgcc-13-dev \
    libpython3-dev \
    libsqlite3-0 \
    libstdc++-13-dev \
    libxml2-dev \
    libz3-dev \
    pkg-config \
    tzdata \
    zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*

# Swift toolchainのダウンロードとインストール
ARG SWIFT_VERSION=5.10.1
ARG SWIFT_PLATFORM=ubuntu24.04
RUN SWIFT_URL="https://download.swift.org/swift-${SWIFT_VERSION}-release/ubuntu2404/swift-${SWIFT_VERSION}-RELEASE/swift-${SWIFT_VERSION}-RELEASE-${SWIFT_PLATFORM}.tar.gz" \
    && curl -fsSL "$SWIFT_URL" -o swift.tar.gz \
    && tar -xzf swift.tar.gz --directory /opt \
    && rm swift.tar.gz \
    && ln -s /opt/swift-${SWIFT_VERSION}-RELEASE-${SWIFT_PLATFORM}/usr/bin/swift /usr/local/bin/swift \
    && ln -s /opt/swift-${SWIFT_VERSION}-RELEASE-${SWIFT_PLATFORM}/usr/bin/swiftc /usr/local/bin/swiftc

# Claude Codeのインストール（ネイティブバイナリ）
RUN curl -fsSL https://claude.ai/install.sh | bash \
    && ln -sf /root/.claude/bin/claude /usr/local/bin/claude

# Gitの設定
RUN git config --global user.email "agent@parallel-dev.local" \
    && git config --global user.name "Claude Code Agent" \
    && git config --global init.defaultBranch main

# Python（uvx用）
RUN apt-get update && apt-get install -y \
    python3 \
    python3-pip \
    pipx \
    && rm -rf /var/lib/apt/lists/* \
    && pipx ensurepath

# MCP関連ツールのプリインストール
RUN npm install -g \
    @anthropic-ai/claude-code \
    @modelcontextprotocol/server-sequential-thinking

# 作業ディレクトリ
WORKDIR /workspace

# エントリポイント
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

ENTRYPOINT ["/entrypoint.sh"]
