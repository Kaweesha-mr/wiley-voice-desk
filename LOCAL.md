# Run on your local computer (offline-friendly Docker)

Corporate WSL often blocks **pypi.org** and may not ship **Python 3.12**.  
This package includes a **`wheelhouse/`** and a **root Dockerfile** that installs with `pip --no-index` inside a `python:3.12-slim` image — **no host Python 3.12 / apt / PyPI needed**.

## 1. Unpack into Linux home (not `/mnt/c`)
```bash
cd ~
rm -rf wiley-voice-desk
tar -xzf /mnt/c/Users/kmarasing/Documents/dev/wiley-voice-desk-portable.tgz
cd wiley-voice-desk
```

## 2. AWS in `.env` (use existing auth — no SSO login)
```bash
cp -n .env.example .env
aws configure export-credentials --profile kaweeshamr --format env > /tmp/wiley-aws.env
bash scripts/load-aws-from-sso-export.sh /tmp/wiley-aws.env
rm -f /tmp/wiley-aws.env
```

## 3. Start everything (infra + backend + frontend)
```bash
chmod +x scripts/*.sh
./scripts/run-local-docker.sh
```

Open **http://localhost:8080** → Start call → allow mic/speakers.

## Models
- Voice `amazon.nova-2-5-sonic` · Chat `amazon.nova-lite-v1:0` · Region `us-east-1`

## Troubleshooting
- Compose networking broken: `bash scripts/fix-docker-net.sh`
- Prefer `/livez` for liveness; `/health` probes deps and can look degraded briefly
- Do **not** use host Python 3.14 or `pip install` from pypi.org for this POC
