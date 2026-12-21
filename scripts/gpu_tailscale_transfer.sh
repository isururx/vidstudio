#!/usr/bin/env bash
# Run inside the Vast.ai template after the Tailscale package is installed.
# Configure TAILSCALE_AUTH_KEY as an ephemeral, tagged key in the Vast template.
set -Eeuo pipefail

: "${TAILSCALE_AUTH_KEY:?TAILSCALE_AUTH_KEY is required}"
: "${VIDSTUDIO_TAILSCALE_HOST:?Set the Windows PC Tailscale IP or DNS name}"
: "${VIDSTUDIO_TRANSFER_TOKEN:?VIDSTUDIO_TRANSFER_TOKEN is required}"
: "${VIDSTUDIO_JOB_ID:?VIDSTUDIO_JOB_ID is required}"
: "${COMFYUI_OUTPUT_DIR:=/workspace/ComfyUI/output}"

if ! command -v tailscale >/dev/null 2>&1; then
  echo "tailscale CLI is missing. Install Tailscale in the Vast template first." >&2
  exit 2
fi

# Start the daemon if the template does not already manage it.
if ! pgrep -x tailscaled >/dev/null 2>&1; then
  tailscaled --state=/var/lib/tailscale/tailscaled.state &
  for _ in $(seq 1 30); do
    tailscale status >/dev/null 2>&1 && break
    sleep 1
  done
fi

tailscale up --auth-key="${TAILSCALE_AUTH_KEY}" \
  --hostname="vidstudio-gpu-${VIDSTUDIO_JOB_ID}" \
  --accept-dns=false --accept-routes=false --ssh=false

# Send only regular files, never symlinks. The receiver verifies size and SHA-256.
find "${COMFYUI_OUTPUT_DIR}" -maxdepth 1 -type f -print0 | while IFS= read -r -d '' file; do
  name="$(basename "$file")"
  curl --fail --silent --show-error --retry 5 --retry-all-errors \
    --retry-delay 3 --upload-file "$file" \
    -H "X-VidStudio-Transfer-Token: ${VIDSTUDIO_TRANSFER_TOKEN}" \
    "http://${VIDSTUDIO_TAILSCALE_HOST}:8000/api/transfers/${VIDSTUDIO_JOB_ID}/${name}"
done

echo "All ComfyUI output files transferred. Verify receiver responses before destroying this instance."
