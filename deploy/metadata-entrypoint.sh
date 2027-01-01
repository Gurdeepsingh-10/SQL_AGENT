#!/bin/sh
set -eu
# Staging-only, ephemeral self-signed server certificate. Private key is not
# embedded in an image or committed. Public deployments require their own CA.
mkdir -p /tmp/metadata-tls
openssl req -new -newkey rsa:2048 -x509 -sha256 -days 30 -nodes     -subj "/CN=metadata"     -keyout /tmp/metadata-tls/server.key     -out /tmp/metadata-tls/server.crt >/dev/null 2>&1
chmod 600 /tmp/metadata-tls/server.key
chown -R postgres:postgres /tmp/metadata-tls
exec /usr/local/bin/docker-entrypoint.sh "$@" -c ssl=on     -c ssl_cert_file=/tmp/metadata-tls/server.crt -c ssl_key_file=/tmp/metadata-tls/server.key
