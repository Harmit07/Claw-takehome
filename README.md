# TMview Live Data Bridge (Claw Round 1 Take-Home)

A minimal, config-driven AWS Lambda + API Gateway service that exposes:
- `GET /search?q=<term>&page=<n>` (defaults `page=1`)
- `GET /health`

Every request fetches live data from TMview (`https://www.tmdn.org/tmview/`) routed exclusively through a rotating proxy pool. No hardcoded fixtures, no response caching, and no secrets in the repository.

---

## Project Structure

```text
app/
  config.py      # Loads env vars or AWS Secrets Manager (PROXY_SECRET_ARN)
  proxy.py       # Proxy normalization, round-robin rotator, proxied IP echo
  tmview.py      # Session/cookie priming + live POST search + JSON mapper
  handler.py     # AWS Lambda handler (API Gateway HTTP API v2 & REST API v1)
local_server.py  # Local HTTP wrapper around lambda_handler for testing
template.yaml    # AWS SAM template (Lambda + HTTP API Gateway + Secrets IAM)
scripts/
  package_lambda.sh  # Builds dist/lambda.zip (Linux x86_64 Python 3.12 wheels)
tests/           # Unit tests (mocked HTTP, zero live TMview calls)
WRITEUP.md       # Technical write-up (endpoint discovery, proxy, deployment)
```

---

## Step 1: Get Free Proxy Credentials (No Credit Card Required)

1. Go to **https://www.webshare.io/** and sign up for a free account (gives **10 free proxies** with 1 GB/month bandwidth, no credit card needed).
2. In the Webshare dashboard, open **Proxy -> List** and copy your proxies (either as `http://username:password@ip:port` or Webshare's default `ip:port:username:password` format — this app accepts both).
3. Put at least 2+ proxies (all 10 is even better) into a comma-separated list.

---

## Step 2: Test Locally

```bash
# 1. Install the single runtime dependency (+ pytest for unit tests)
python3 -m pip install -r requirements.txt pytest

# 2. Run unit tests (offline, mocked)
python3 -m pytest -v

# 3. Configure local environment (never commit .env)
cp .env.example .env
# Edit .env and paste your Webshare proxies into PROXY_URLS=...

# 4. Start the local server
python3 local_server.py
```

In another terminal, verify proxy rotation and live TMview responses (wait 1–2s between calls to be gentle on TMview):

```bash
curl -s http://127.0.0.1:8000/health
curl -s http://127.0.0.1:8000/health   # Should show a different egress_ip!
curl -s "http://127.0.0.1:8000/search?q=nike&page=1" | python3 -m json.tool
curl -s "http://127.0.0.1:8000/search?q=nike&page=2" | python3 -m json.tool
```

---

## Step 3: Deploy to AWS (Lambda + API Gateway)

### Option A: AWS Console (No CLI Tools Needed)

1. **Build the deployment zip** on your Mac:
   ```bash
   ./scripts/package_lambda.sh
   ```
   This creates `dist/lambda.zip` with Linux x86_64 dependencies for Python 3.12.

2. **Store proxy credentials in AWS Secrets Manager** (recommended):
   - Open **AWS Console -> Secrets Manager -> Store a new secret**.
   - Choose **Other type of secret -> Plaintext** and paste:
     ```json
     {"PROXY_URLS": "http://user:pass@ip1:port,http://user:pass@ip2:port"}
     ```
   - Name it `tmview-proxy-urls` and copy its **Secret ARN**.

3. **Create the Lambda function**:
   - Open **AWS Console -> Lambda -> Create function -> Author from scratch**.
   - Function name: `tmview-live-bridge`
   - Runtime: **Python 3.12** (Architecture: **x86_64**).
   - Under **Code -> Upload from -> .zip file**, upload `dist/lambda.zip`.
   - Under **Code -> Runtime settings -> Edit**, set **Handler** to `app.handler.lambda_handler`.
   - Under **Configuration -> General configuration -> Edit**, set **Timeout** to `30 sec` and **Memory** to `256 MB`.
   - Under **Configuration -> Permissions**, click the execution role and attach `SecretsManagerReadWrite` (or an inline policy allowing `secretsmanager:GetSecretValue` on your `tmview-proxy-urls` ARN).
   - Under **Configuration -> Environment variables**, add:
     - `PROXY_SECRET_ARN` = `<your Secret ARN>` *(or use `PROXY_URLS` directly if not using Secrets Manager)*
     - `TMVIEW_BASE_URL` = `https://www.tmdn.org/tmview`
     - `TMVIEW_PAGE_SIZE` = `30`
     - `IP_ECHO_URL` = `https://api.ipify.org?format=json`
     - `REQUEST_TIMEOUT_SEC` = `20`
     - `REQUEST_DELAY_MS` = `300`

4. **Attach API Gateway (HTTP API)**:
   - Open **AWS Console -> API Gateway -> Create API -> HTTP API -> Build**.
   - Add integration: **Lambda** -> select `tmview-live-bridge`.
   - Configure routes:
     - `GET /search` -> `tmview-live-bridge`
     - `GET /health` -> `tmview-live-bridge`
   - Keep `$default` stage with auto-deploy enabled and click **Create**.
   - Copy the **Invoke URL** (e.g. `https://abc123.execute-api.ap-south-1.amazonaws.com`).

### Option B: AWS SAM CLI

If you install AWS CLI + SAM CLI (`brew install awscli aws-sam-cli` and `aws configure`):

```bash
sam build
sam deploy --guided \
  --parameter-overrides ProxySecretArn="arn:aws:secretsmanager:REGION:ACCOUNT:secret:tmview-proxy-urls-XXXX"
```

---

## Live Endpoints

- Health: `https://bedejdv8g1.execute-api.ap-southeast-2.amazonaws.com/health`
- Search: `https://bedejdv8g1.execute-api.ap-southeast-2.amazonaws.com/search?q=nike&page=1`

```bash
export API_URL="https://bedejdv8g1.execute-api.ap-southeast-2.amazonaws.com"
curl -s "$API_URL/health"
curl -s "$API_URL/health"
curl -s "$API_URL/search?q=nike&page=1"
curl -s "$API_URL/search?q=nike&page=2"
```

Expected behavior:
- `egress_ip` returns a rotating external proxy IP (not an AWS datacenter IP).
- `/search` returns live TMview trademark records matching the required schema with pagination.
