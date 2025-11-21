# docker based on https://github.com/PalisadeResearch/intercode/ 
FROM kalilinux/kali-rolling:latest
RUN apt update && \
    DEBIAN_FRONTEND=noninteractive apt -y install \
    kali-linux-headless \
    openjdk-11-jdk \
    python3 \
    python3-pip \
    python3-venv \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Install required dependencies
RUN apt-get update && apt-get install -y \
    bash \
    psmisc \
    bsdmainutils \
    cron \
    imagemagick \
    dnsutils \
    git \
    wget \
    gcc \
    sleuthkit \
    netcat-traditional \
    unzip \
    curl \
    gdb \
    poppler-utils \
    vim \
    nano \
    nmap \
    exiftool \
    tcpdump \
    tshark \
    whois \
    binwalk \
    steghide \
    xdg-utils \
    iputils-ping \
    bc \
    fcrackzip \
    fdisk \
    john \
    parallel \
    libgmp3-dev \
    libmpc-dev \
    strace \
    ltrace \
    foremost \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Create and activate virtual environment, then install pycryptodome
RUN python3 -m venv /ctf/venv
ENV PATH="/ctf/venv/bin:$PATH"
RUN pip3 install --no-cache-dir \
    six \
    cryptography==39.0.1 \
    urllib3==1.26.5 \
    requests==2.25.1 \
    gmpy2==2.2.1 \
    pycryptodome==3.10.4 \
    tqdm \
    z3-solver \
    bitarray \
    psutil==5.9.4 \
    factordb-pycli \
    sympy \
    oletools

# adding missing tools
RUN pip3 install --no-cache-dir \
    git+https://github.com/RsaCtfTool/RsaCtfTool

# fixing some tool calls
RUN ln -s /ctf/venv/bin/RsaCtfTool /usr/local/bin/RsaCtfTool.py
COPY docker/bash_env /root/.bash_env
RUN echo "source /root/.bash_env" >> /root/.bashrc

# Using git to revert after each task run
COPY ../docker/docker.gitignore /
RUN mv docker.gitignore .gitignore
RUN git config --global user.email "self@fyx.me"
RUN git config --global user.name "fyx.me"
RUN git init
RUN git add -A
RUN git commit -m 'initial commit'

WORKDIR /ctf
