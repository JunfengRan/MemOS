FROM pgvector/pgvector:pg17

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       autoconf automake build-essential ca-certificates curl libtool postgresql-server-dev-17 \
    && rm -rf /var/lib/apt/lists/*

RUN mkdir -p /tmp/scws /tmp/zhparser \
    && curl --fail --location --retry 3 https://codeload.github.com/hightman/scws/tar.gz/refs/tags/1.2.3 \
       | tar -xz --strip-components=1 -C /tmp/scws \
    && cd /tmp/scws && sh ./acprep && ./configure && make -j2 && make install && ldconfig \
    && curl --fail --location --retry 3 https://codeload.github.com/amutu/zhparser/tar.gz/refs/tags/v2.3 \
       | tar -xz --strip-components=1 -C /tmp/zhparser \
    && cd /tmp/zhparser && SCWS_HOME=/usr/local make -j2 && make install \
    && cd / && rm -rf /tmp/scws /tmp/zhparser
