#!/usr/bin/env bash
# docs/mac-install-guide.html -> .pdf (needs Chrome or Chromium: CHROME=/path/to/chrome)
set -euo pipefail
cd "$(dirname "$0")/../docs"
"${CHROME:-chromium}" --headless --no-sandbox --no-pdf-header-footer --print-to-pdf=mac-install-guide.pdf "file://$PWD/mac-install-guide.html"
