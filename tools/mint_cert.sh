#!/bin/sh
# Mint the client certificate the units accept. Local only: touches no appliance and no network.
# The UUID is a Samsung cloud service identity that the units' factory ACL grants full access to.
# It is published in smartthings-local's setup_cert.py. The units tested here did not check who
# signed the certificate, so it is self-signed.
set -eu
OUT="${1:-certs}"
UUID="${UUID:-ab0b0ac4-aae9-4958-a04d-8ec36fe1b2f9}"
mkdir -p "$OUT"; chmod 700 "$OUT"
cat > "$OUT/ext.cnf" <<CNF
basicConstraints = CA:FALSE
keyUsage = digitalSignature, keyEncipherment
extendedKeyUsage = clientAuth, serverAuth
subjectAltName = @alt_names
[alt_names]
URI.1 = urn:uuid:$UUID
URI.2 = uri:uuid:$UUID
URI.3 = uuid:$UUID
CNF
openssl genrsa -out "$OUT/client.key" 2048 2>/dev/null
chmod 600 "$OUT/client.key"
openssl req -new -key "$OUT/client.key" -out "$OUT/client.csr" -subj "/OU=uuid:$UUID/CN=urn:uuid:$UUID"
openssl x509 -req -in "$OUT/client.csr" -signkey "$OUT/client.key" -out "$OUT/client.pem" \
  -days 3650 -extfile "$OUT/ext.cnf" -sha256 2>/dev/null
rm -f "$OUT/client.csr" "$OUT/ext.cnf"
openssl x509 -in "$OUT/client.pem" -noout -subject -enddate
