#!/bin/sh
# Isolated CI target, not for production. Only the public cert leaves this container.
set -eu
mkdir -p /tmp/ci-target-tls /target-ca
openssl req -new -newkey rsa:2048 -x509 -sha256 -days 2 -nodes \
  -subj "/CN=target-db" -addext "subjectAltName=DNS:target-db" \
  -keyout /tmp/ci-target-tls/server.key \
  -out /tmp/ci-target-tls/server.crt >/dev/null 2>&1
chmod 600 /tmp/ci-target-tls/server.key
chown -R postgres:postgres /tmp/ci-target-tls
cp /tmp/ci-target-tls/server.crt /target-ca/target.crt
chmod 644 /target-ca/target.crt
exec /usr/local/bin/docker-entrypoint.sh "$@" -c ssl=on \
  -c ssl_cert_file=/tmp/ci-target-tls/server.crt -c ssl_key_file=/tmp/ci-target-tls/server.key
