# Optional Nginx configs (not part of Lab Fixed-Host Profile)

The default deployment profile is **实验室固定机部署** (ADR-0003): Gunicorn
listens on `0.0.0.0:8000` over HTTP with no reverse proxy.

`bacterial-assembly.conf` is kept only as a reference if you later choose a
non-default HTTPS reverse-proxy layout. `deploy/install_host.sh` does **not**
install Nginx or copy this file.
