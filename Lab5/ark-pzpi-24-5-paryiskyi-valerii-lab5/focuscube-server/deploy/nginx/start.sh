#!/bin/sh
# Start command of the Nginx container: Nginx itself plus a watcher of the TLS certificate.
# When the administrator installs a new certificate through the API, the watcher checks the
# configuration and reloads Nginx without dropping connections; a broken pair keeps the old one.
CERT=/etc/nginx/certs/cert.pem

watch_certificate() {
    last=$(stat -c %Y "$CERT" 2>/dev/null)
    while sleep 5; do
        now=$(stat -c %Y "$CERT" 2>/dev/null)
        [ "$now" = "$last" ] && continue
        last=$now
        sleep 1  # the key and the certificate are written one after another
        if nginx -t -q; then
            nginx -s reload && echo "watch-certificate: new certificate loaded"
        else
            echo "watch-certificate: new certificate rejected by nginx -t, the old one stays"
        fi
    done
}

watch_certificate &
exec nginx -g "daemon off;"
