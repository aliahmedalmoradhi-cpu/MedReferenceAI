#!/usr/bin/env bash
set -euo pipefail

# Unified $0 Production Deployment Script for MedReference AI
# Fixed Development Branch: develop
# Fixed Production Branch : rebuild-v0-2  -> Hugging Face Space: Bashar2584/MedReferenceAI

PROD_BRANCH="rebuild-v0-2"
HF_SPACE_ID="Bashar2584/MedReferenceAI"
LIVE_URL="https://bashar2584-medreferenceai.hf.space"
CONFIRM_DEPLOY=0
SKIP_TESTS=0

for arg in "$@"; do
  case "$arg" in
    --confirm-deploy) CONFIRM_DEPLOY=1 ;;
    --skip-tests) SKIP_TESTS=1 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

CUR_BRANCH="$(git rev-parse --abbrev-ref HEAD)"
CUR_SHA="$(git rev-parse --short HEAD)"

echo "=== MedReference AI Unified Production Deploy ==="
echo "Current branch : ${CUR_BRANCH} (${CUR_SHA})"
echo "Production ref : ${PROD_BRANCH}"
echo "Target HF Space: ${HF_SPACE_ID} (${LIVE_URL})"

if [[ "${CUR_BRANCH}" != "${PROD_BRANCH}" ]]; then
  echo "ERROR: Production deployments must run from '${PROD_BRANCH}' (currently on '${CUR_BRANCH}')." >&2
  echo "Merge 'develop' into '${PROD_BRANCH}' first, then re-run." >&2
  exit 1
fi

if [[ -n "$(git status --porcelain -- ':!.firebaserc')" ]]; then
  echo "ERROR: Working tree has uncommitted changes. Commit or stash before deploying." >&2
  exit 1
fi

if [[ "${SKIP_TESTS}" -eq 0 ]]; then
  PYTEST_BIN="/tmp/medref-venv/bin/pytest"
  [[ -x "${PYTEST_BIN}" ]] || PYTEST_BIN="pytest"
  echo "Running pre-deploy verification tests..."
  PYTHONPATH=. "${PYTEST_BIN}" -q
fi

if [[ "${CONFIRM_DEPLOY}" -eq 0 ]]; then
  echo "DRY-RUN OK: Branch '${PROD_BRANCH}' (${CUR_SHA}) is clean and verified."
  echo "To deploy to ${HF_SPACE_ID}, re-run with: HF_TOKEN=... $0 --confirm-deploy"
  exit 0
fi

if [[ -z "${HF_TOKEN:-}" ]]; then
  echo "ERROR: HF_TOKEN environment variable is required for --confirm-deploy." >&2
  exit 1
fi

PYTHON_BIN="/tmp/medref-venv/bin/python"
[[ -x "${PYTHON_BIN}" ]] || PYTHON_BIN="python3"

"${PYTHON_BIN}" - <<'PY'
import os, subprocess, sys, time
from huggingface_hub import HfApi

token = os.environ["HF_TOKEN"]
repo_id = "Bashar2584/MedReferenceAI"
sha = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
api = HfApi(token=token)
api.upload_folder(
    folder_path=".",
    repo_id=repo_id,
    repo_type="space",
    commit_message=f"Deploy production rebuild-v0-2 ({sha})",
    ignore_patterns=[
        ".git", ".git/*", ".firebaserc", ".env*", "README.md",
        "__pycache__", "**/__pycache__/*", ".pytest_cache", ".pytest_cache/*",
        "tests", "tests/*", "*.pyc",
    ],
)
for _ in range(45):
    st = api.space_info(repo_id).runtime.stage
    print(f"HF Space stage: {st}", flush=True)
    if st == "RUNNING":
        sys.exit(0)
    if st in {"BUILD_ERROR", "RUNTIME_ERROR", "CONFIG_ERROR"}:
        sys.exit(1)
    time.sleep(10)
sys.exit(1)
PY

echo "Verifying live /healthz..."
curl -fsS "${LIVE_URL}/healthz"
echo ""
echo "Deployment complete."
