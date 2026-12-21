# Deploy on Firebase App Hosting and Cloud Run

| Part | Runs on | Region |
| --- | --- | --- |
| `ui/` | Firebase App Hosting (`zcloud-voice-ui`) | `asia-southeast1`; App Hosting is not offered in `asia-south1` |
| `api/` | Cloud Run (`zcloud-voice-api`) | `asia-south1` |
| Database, auth | Supabase PostgreSQL, Firebase Auth (unchanged) | |
| Files | Firebase Storage, through its S3-compatible API | |

Browser HTTP calls go to the UI's own `/api/v1/*`, which proxies to Cloud Run.
Live audio signaling WebSockets connect to Cloud Run directly.

## Before the first deploy

1. Put the project on the Blaze plan. Log in: `gcloud auth login` and `firebase login`.
2. `git submodule update --init pipecat`
3. **Redis.** The API needs it to start and Cloud Run does not provide one. Use
   an external TLS Redis such as Upstash, or Memorystore (which also needs VPC
   egress flags added to both `gcloud run` commands in the script).
4. **Storage keys.** Create HMAC keys for a service account that can manage
   objects in the bucket:

   ```bash
   gcloud storage hmac create SERVICE_ACCOUNT_EMAIL --project zcloud-voice-saas-bc93f
   ```

5. **TURN.** Cloud Run accepts no inbound UDP, so browser (WebRTC) calls need a
   TURN server hosted elsewhere (`TURN_HOST`, `TURN_SECRET`).

## Input files (git-ignored)

`api/.env.cloudrun` holds the API environment. The file is read by a shell, so
quote values containing spaces, `&`, `$` or JSON with single quotes.

```bash
ENVIRONMENT=production
DATABASE_URL='postgresql+asyncpg://...'
REDIS_URL='rediss://...'
UI_APP_URL=https://zcloud-voice-ui--zcloud-voice-saas-bc93f.asia-southeast1.hosted.app
FIREBASE_STORAGE_BUCKET=zcloud-voice-saas-bc93f.firebasestorage.app
AWS_ACCESS_KEY_ID=...       # HMAC access key
AWS_SECRET_ACCESS_KEY=...   # HMAC secret
TURN_HOST=...
TURN_SECRET=...
# plus the rest of your Railway variables
```

Do not set `MINIO_ENDPOINT`, `ENABLE_AWS_S3`, `BACKEND_API_ENDPOINT`,
`RUN_MIGRATIONS` or `PROXY_SHARED_SECRET`; the script manages these.
Copy the Railway secrets exactly, especially encryption and signing keys.

`ui/.env.apphosting` holds `NEXT_PUBLIC_FIREBASE_API_KEY`, `..._AUTH_DOMAIN`,
`..._PROJECT_ID`, `..._STORAGE_BUCKET`, `..._MESSAGING_SENDER_ID`, `..._APP_ID`,
`..._MEASUREMENT_ID` and `NEXT_PUBLIC_RAZORPAY_KEY_ID`.

## Deploy

```bash
./scripts/deploy_firebase_stack.sh
```

`MIN_INSTANCES=0` stops idle billing, but queued jobs and campaigns then stall
while no instance is up. Keep `MAX_INSTANCES=1`: each instance runs its own
campaign orchestrator and ARI manager.

## App Hosting secrets by hand

The script runs these for you. `API_URL` is the Cloud Run URL.

```bash
P=zcloud-voice-saas-bc93f
printf '%s' "$API_URL" | firebase apphosting:secrets:set BACKEND_URL --data-file - --project $P
printf '%s' "wss://${API_URL#https://}" | firebase apphosting:secrets:set NEXT_PUBLIC_WS_BACKEND_URL --data-file - --project $P
firebase apphosting:secrets:set PROXY_SHARED_SECRET --project $P   # same value the API has
firebase apphosting:secrets:set NEXT_PUBLIC_FIREBASE_API_KEY --project $P
firebase apphosting:secrets:set NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN --project $P
firebase apphosting:secrets:set NEXT_PUBLIC_FIREBASE_PROJECT_ID --project $P
firebase apphosting:secrets:set NEXT_PUBLIC_FIREBASE_STORAGE_BUCKET --project $P
firebase apphosting:secrets:set NEXT_PUBLIC_FIREBASE_MESSAGING_SENDER_ID --project $P
firebase apphosting:secrets:set NEXT_PUBLIC_FIREBASE_APP_ID --project $P
firebase apphosting:secrets:set NEXT_PUBLIC_FIREBASE_MEASUREMENT_ID --project $P
firebase apphosting:secrets:set NEXT_PUBLIC_RAZORPAY_KEY_ID --project $P
firebase apphosting:secrets:grantaccess BACKEND_URL,NEXT_PUBLIC_WS_BACKEND_URL,PROXY_SHARED_SECRET,NEXT_PUBLIC_FIREBASE_API_KEY,NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN,NEXT_PUBLIC_FIREBASE_PROJECT_ID,NEXT_PUBLIC_FIREBASE_STORAGE_BUCKET,NEXT_PUBLIC_FIREBASE_MESSAGING_SENDER_ID,NEXT_PUBLIC_FIREBASE_APP_ID,NEXT_PUBLIC_FIREBASE_MEASUREMENT_ID,NEXT_PUBLIC_RAZORPAY_KEY_ID --backend zcloud-voice-ui --location asia-southeast1 --project $P
```

## After the first deploy

- Add the UI domain to Firebase Auth's authorized domains.
- Point Google OAuth redirect URIs, Razorpay webhooks and telephony webhooks at
  the new Cloud Run URL.
- Copy existing recordings and documents out of Railway's MinIO. Records saved
  with the `minio` backend still look for MinIO, so they need their objects
  copied to the bucket and their `storage_backend` changed to `s3`.
- Check rate limiting sees real client addresses: the UI assumes App Hosting
  adds two `X-Forwarded-For` entries (`PROXY_CLIENT_IP_HOPS` in
  `ui/apphosting.yaml`).
- Make one browser test call and one phone call.
