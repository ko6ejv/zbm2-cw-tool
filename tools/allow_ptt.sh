#!/usr/bin/env bash
# Linux: let the "audio" group work the PTT switch of a DigiRig Lite (C-Media USB sound chip).
# Without this only root may, and the radio never transmits. Needed once; install_uconsole.sh runs it too.
set -euo pipefail
sudo mkdir -p /etc/udev/rules.d
echo 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="0d8c", GROUP="audio", MODE="0660"' |
  sudo tee /etc/udev/rules.d/70-zbm2-digirig-lite.rules >/dev/null
sudo usermod -aG audio "${USER:-$(id -un)}"
# apply now, no replugging (a container has no udev: nothing to do)
{ sudo udevadm control --reload-rules && sudo udevadm trigger --subsystem-match=hidraw --action=change; } 2>/dev/null || true
echo "DigiRig Lite PTT allowed. If the app still can't key it, log out and back in once."
