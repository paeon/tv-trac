#!/bin/sh
set -e
set -u

# Run VLC with the Qt GUI (as the image normally does) plus the HTTP remote
# interface, so TV-Trac can send "play this file" commands. The HTTP interface
# listens on 8080 inside the container (internal network only).
cd /storage
exec /usr/bin/qvlc \
    --extraintf http \
    --http-host 0.0.0.0 \
    --http-port 8080 \
    --http-password tvtrac
