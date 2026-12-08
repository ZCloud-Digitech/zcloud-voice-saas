# Z Cloud Voice

**Z Cloud Voice** is a 24/7 AI Call Agent SaaS platform by **ZCloud Digitech** for building, deploying, and managing conversational voice AI workflows across telephony, SIP, WebRTC, and embeddable web widgets.

## Core Capabilities

- **Visual Voice Workflow Builder**: Design multi-step conversational AI agents with branching logic, global nodes, tool calls, knowledge-base retrieval, and pre-call context fetching.
- **24/7 Telephony & WebRTC**: Connect Twilio, Plivo, Telnyx, Cloudonix, Exotel, Vobiz, Asterisk ARI, and browser WebRTC / embeddable widgets.
- **Multi-Provider AI Stack & Failover**: Configure LLMs, STT, TTS, and Realtime voice models with automated failover and live usage tracking.
- **Campaigns, Billing & HQ Operations**: Run outbound campaigns, monitor live call logs and transcripts, sync results to Google Sheets / n8n webhooks, and manage Razorpay subscriptions and quotas.

## Architecture

- **Frontend (`ui/`)**: Next.js 15, React 19, TypeScript, Tailwind CSS
- **Backend (`api/`)**: Python, FastAPI, SQLAlchemy (async), PostgreSQL, Redis / ARQ, MinIO
- **Voice Runtime (`pipecat/`)**: Real-time audio & conversational pipeline

## Local Development

```bash
uv run scripts/dev.py setup
uv run scripts/dev.py up -d
uv run scripts/dev.py status --json
```

For billing, WhatsApp OTP, and webhook configuration, see:
- [Billing & WhatsApp Setup](docs/billing-and-whatsapp.md)
- [n8n Webhooks](docs/n8n-webhooks.md)

## Support

- **Company**: ZCloud Digitech
- **Support Email**: [zclouddigitech@gmail.com](mailto:zclouddigitech@gmail.com)

## License

See [LICENSE](LICENSE).
