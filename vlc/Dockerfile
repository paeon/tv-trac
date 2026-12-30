FROM jlesage/vlc

# Enable VLC's HTTP remote-control interface so TV-Trac can tell VLC to play a
# specific file (auto-play). The stock image only exposes the GUI web UI.
COPY startapp.sh /startapp.sh
RUN chmod +x /startapp.sh
