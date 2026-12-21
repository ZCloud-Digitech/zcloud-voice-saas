#!/usr/bin/env bash
# Deploy the API to Cloud Run and the UI to Firebase App Hosting. Safe to re-run.
# See docs/firebase-cloudrun-deploy.md for the two input files.
set -euo pipefail

PROJECT="${PROJECT:-zcloud-voice-saas-bc93f}"
REGION="${REGION:-asia-south1}"
# App Hosting is not offered in asia-south1; Singapore is the nearest region.
APPHOSTING_REGION="${APPHOSTING_REGION:-asia-southeast1}"
SERVICE="${SERVICE:-zcloud-voice-api}"
BACKEND_ID="zcloud-voice-ui" # must match firebase.json
MIN_INSTANCES="${MIN_INSTANCES:-1}"
MAX_INSTANCES="${MAX_INSTANCES:-1}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
API_ENV_FILE="${API_ENV_FILE:-api/.env.cloudrun}"
UI_ENV_FILE="${UI_ENV_FILE:-ui/.env.apphosting}"
FIREBASE_KEYS=(
  NEXT_PUBLIC_FIREBASE_API_KEY NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN
  NEXT_PUBLIC_FIREBASE_PROJECT_ID NEXT_PUBLIC_FIREBASE_STORAGE_BUCKET
  NEXT_PUBLIC_FIREBASE_MESSAGING_SENDER_ID NEXT_PUBLIC_FIREBASE_APP_ID
  NEXT_PUBLIC_FIREBASE_MEASUREMENT_ID NEXT_PUBLIC_RAZORPAY_KEY_ID
)

die() { echo "ERROR: $*" >&2; exit 1; }
# Read one KEY=value from a dotenv file, without executing the file.
env_value() {
  sed -n "s/^$2=//p" "$1" | tail -n1 | sed -e 's/\r$//' -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/"
}

# --- Preflight: fail before touching the cloud ---------------------------------
for tool in gcloud firebase openssl; do command -v "$tool" >/dev/null || die "$tool is not installed"; done
[[ -f "$API_ENV_FILE" ]] || die "$API_ENV_FILE is missing"
[[ -f "$UI_ENV_FILE" ]] || die "$UI_ENV_FILE is missing"
[[ -f pipecat/pyproject.toml ]] || die "run: git submodule update --init pipecat"
for key in ENVIRONMENT DATABASE_URL REDIS_URL UI_APP_URL AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY FIREBASE_STORAGE_BUCKET; do
  [[ -n "$(env_value "$API_ENV_FILE" "$key")" ]] || die "$key is missing from $API_ENV_FILE"
done
for key in MINIO_ENDPOINT ENABLE_AWS_S3 BACKEND_API_ENDPOINT RUN_MIGRATIONS PROXY_SHARED_SECRET; do
  [[ -z "$(env_value "$API_ENV_FILE" "$key")" ]] || die "remove $key from $API_ENV_FILE"
done
for key in DATABASE_URL REDIS_URL; do
  [[ "$(env_value "$API_ENV_FILE" "$key")" != *@localhost* ]] || die "$key points at localhost"
done
for key in "${FIREBASE_KEYS[@]}"; do
  [[ -n "$(env_value "$UI_ENV_FILE" "$key")" ]] || die "$key is missing from $UI_ENV_FILE"
done

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com firebaseapphosting.googleapis.com --project "$PROJECT"

PROJECT_NUMBER="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"
RUNTIME_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"
# Cloud Run's deterministic URL, known before the first deploy.
API_URL="https://${SERVICE}-${PROJECT_NUMBER}.${REGION}.run.app"

# Add a secret version only when the value changed.
put_secret() { # name file
  if ! gcloud secrets describe "$1" --project "$PROJECT" >/dev/null 2>&1; then
    gcloud secrets create "$1" --replication-policy=automatic --project "$PROJECT"
  elif gcloud secrets versions access latest --secret "$1" --project "$PROJECT" 2>/dev/null | cmp -s - "$2"; then
    return 0
  fi
  gcloud secrets versions add "$1" --data-file="$2" --project "$PROJECT"
}
allow_api_to_read() {
  gcloud secrets add-iam-policy-binding "$1" --project "$PROJECT" \
    --member "serviceAccount:${RUNTIME_SA}" --role roles/secretmanager.secretAccessor >/dev/null
}

# --- Secrets for the API -------------------------------------------------------
put_secret ZCV_API_ENV "$API_ENV_FILE"
if ! gcloud secrets versions access latest --secret PROXY_SHARED_SECRET --project "$PROJECT" >/dev/null 2>&1; then
  openssl rand -hex 32 | tr -d '\n' >"$TMP/proxy"
  put_secret PROXY_SHARED_SECRET "$TMP/proxy"
fi
allow_api_to_read ZCV_API_ENV
allow_api_to_read PROXY_SHARED_SECRET

# --- Build the API image -------------------------------------------------------
gcloud artifacts repositories describe zcloud --location "$REGION" --project "$PROJECT" >/dev/null 2>&1 ||
  gcloud artifacts repositories create zcloud --repository-format=docker --location "$REGION" --project "$PROJECT"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT}/zcloud/${SERVICE}:$(git rev-parse --short HEAD)-$(date +%Y%m%d%H%M%S)"
cat >"$TMP/cloudbuild.yaml" <<YAML
steps:
  - name: gcr.io/cloud-builders/docker
    env: [DOCKER_BUILDKIT=1]
    args: [build, -f, api/Dockerfile, --build-arg, TARGETARCH=amd64, -t, "$IMAGE", .]
images: ["$IMAGE"]
timeout: 3600s
options:
  machineType: E2_HIGHCPU_8
YAML
gcloud builds submit . --config "$TMP/cloudbuild.yaml" --project "$PROJECT"

# --- Migrate, then deploy the API ----------------------------------------------
gcloud run jobs deploy "${SERVICE}-migrate" --image "$IMAGE" --region "$REGION" --project "$PROJECT" \
  --command ./scripts/run_migrate.sh \
  --set-env-vars ENV_FILE=/secrets/api.env \
  --set-secrets /secrets/api.env=ZCV_API_ENV:latest \
  --execute-now --wait

# One container runs the API, ARQ worker, campaign orchestrator and ARI manager,
# so CPU stays allocated and a single instance avoids duplicate schedulers.
gcloud run deploy "$SERVICE" --image "$IMAGE" --region "$REGION" --project "$PROJECT" \
  --port 8000 --cpu 2 --memory 4Gi --concurrency 250 \
  --min-instances "$MIN_INSTANCES" --max-instances "$MAX_INSTANCES" \
  --no-cpu-throttling --cpu-boost --session-affinity --timeout 3600 \
  --allow-unauthenticated \
  --set-env-vars "ENV_FILE=/secrets/api.env,RUN_MIGRATIONS=false,BACKEND_API_ENDPOINT=${API_URL}" \
  --set-secrets "/secrets/api.env=ZCV_API_ENV:latest,PROXY_SHARED_SECRET=PROXY_SHARED_SECRET:latest"

# Browsers upload straight to the bucket with signed URLs, which needs CORS.
UI_URL="$(env_value "$API_ENV_FILE" UI_APP_URL)"
printf '[{"origin":["%s"],"method":["GET","HEAD","PUT"],"responseHeader":["Content-Type","ETag"],"maxAgeSeconds":3600}]' \
  "${UI_URL%/}" >"$TMP/cors.json"
gcloud storage buckets update "gs://$(env_value "$API_ENV_FILE" FIREBASE_STORAGE_BUCKET)" \
  --cors-file "$TMP/cors.json" --project "$PROJECT"

# --- App Hosting ---------------------------------------------------------------
firebase apphosting:backends:get "$BACKEND_ID" --project "$PROJECT" >/dev/null 2>&1 ||
  firebase apphosting:backends:create --backend "$BACKEND_ID" \
    --primary-region "$APPHOSTING_REGION" --root-dir ui --project "$PROJECT"

set_app_secret() { # name value
  printf '%s' "$2" >"$TMP/value"
  if ! gcloud secrets versions access latest --secret "$1" --project "$PROJECT" 2>/dev/null | cmp -s - "$TMP/value"; then
    firebase apphosting:secrets:set "$1" --data-file "$TMP/value" --project "$PROJECT"
  fi
}
set_app_secret BACKEND_URL "$API_URL"
set_app_secret NEXT_PUBLIC_WS_BACKEND_URL "wss://${API_URL#https://}"
for key in "${FIREBASE_KEYS[@]}"; do
  set_app_secret "$key" "$(env_value "$UI_ENV_FILE" "$key")"
done
SECRET_NAMES="BACKEND_URL,NEXT_PUBLIC_WS_BACKEND_URL,PROXY_SHARED_SECRET,$(IFS=,; echo "${FIREBASE_KEYS[*]}")"
firebase apphosting:secrets:grantaccess "$SECRET_NAMES" --backend "$BACKEND_ID" \
  --location "$APPHOSTING_REGION" --project "$PROJECT"

firebase deploy --only "apphosting:${BACKEND_ID}" --project "$PROJECT"

echo "API: $API_URL"
echo "UI:  https://${BACKEND_ID}--${PROJECT}.${APPHOSTING_REGION}.hosted.app"
