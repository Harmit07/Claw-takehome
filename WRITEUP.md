# TMview Live Data Bridge — Technical Write-Up

**Live Endpoints:**
- Health: `https://bedejdv8g1.execute-api.ap-southeast-2.amazonaws.com/health`
- Search: `https://bedejdv8g1.execute-api.ap-southeast-2.amazonaws.com/search?q=nike&page=1`

---

## a. How I Found the Data Endpoint

Opening `https://www.tmdn.org/tmview/` returns a minimal 531-byte SPA HTML shell (`<div id="main"></div>` + bundled JS) with no trademark rows in the HTML. Inspecting the frontend bundle and XHR traffic when searching for `nike` reveals how the SPA loads results:

1. **Session / Cookie Priming Request:**
   - `GET https://www.tmdn.org/tmview/`
   - Sets `traefik_persistence` and F5 BIG-IP ASM cookies (`TS01919f74`, `TS0fbbc5f3027`) required by the upstream edge/WAF.

2. **Live Trademark Search Request:**
   - **Method & URL:** `POST https://www.tmdn.org/tmview/api/search/results?translate=true`
   - **Key Headers:**
     - `Accept: application/json`
     - `Content-Type: application/json; charset=utf-8`
     - `Origin: https://www.tmdn.org`
     - `Referer: https://www.tmdn.org/tmview/`
     - `User-Agent: Mozilla/5.0 (...) Chrome/131.0.0.0 Safari/537.36`
     - `X-XSRF-Token: <cookie>` (sent automatically if an `XSRF-TOKEN` cookie is issued)
   - **JSON Body:**
     ```json
     {
       "page": "1",
       "pageSize": "30",
       "criteria": "C",
       "basicSearch": "nike"
     }
     ```
   - **Response Shape:** Returns `{"tradeMarks": [...], "page": 1, "totalPages": 533, "totalResults": 15989}`, where each row exposes `tmName`, `tmOffice`, `tradeMarkStatus`, `applicationNumber`, `niceClass`, `applicantName` (array), `applicationDate` (ISO timestamp), `ST13`, and `tmOfficeURL`.

---

## b. What Broke First and How I Fixed It

1. **Silent WAF Rejection (`HTTP 200` HTML instead of JSON):**
   Sending a direct `POST` to `/tmview/api/search/results?translate=true` without primed cookies and browser headers returned **HTTP 200** with an F5 BIG-IP ASM rejection page (`<title>Request Rejected</title>The requested URL was rejected...`), which breaks naive `response.json()` parsing.
   - **Fix:** Each search creates an isolated `requests.Session` (with `trust_env=False`), primes cookies via `GET /tmview/`, waits `300 ms` (`REQUEST_DELAY_MS`) to stay gentle, sends full `Origin`/`Referer`/`User-Agent` headers, and explicitly detects `"Request Rejected"` in HTML responses before parsing JSON.

2. **Schema Normalization & Pagination:**
   TMview returns `applicantName` as a list (e.g., `["NIKE INNOVATE C.V."]`), `applicationDate` as an ISO datetime (`"2002-01-10T12:00:00.000Z"`), and expects stringified `"page"` / `"pageSize"` in the search body.
   - **Fix:** `map_tmview_item()` joins `applicantName` into a string, normalizes `applicationDate` to `YYYY-MM-DD`, casts `niceClass` to `list[int]`, falls back to `https://www.tmdn.org/tmdsview-cdc/trademark/data/<ST13>` if `tmOfficeURL` is absent, and forwards `page` (defaulting to `1`) cleanly.

---

## c. Proxy & Rotation Strategy

- **Provider & Why:** Configured a pool of external HTTP proxies via **Webshare** (`PROXY_URLS`) rather than direct AWS Lambda egress, because cloud datacenter IP ranges are prone to WAF throttling/blocking by F5 ASM and the brief requires non-datacenter proxy egress.
- **Rotation Strategy:** `ProxyRotator` parses `PROXY_URLS` (or `PROXY_SECRET_ARN`), starts at a randomized offset on Lambda cold start (so cold invocations don't all hit proxy #0), and rotates round-robin with a thread lock across warm invocations. Both TMview calls and the `api.ipify.org` IP-echo call inside a `/search` request use the **exact same selected proxy** so `egress_ip` accurately reflects the TMview exit IP. There is no fallback to direct egress (`503` if unconfigured).
- **Evidence (Observed):**
  - Call 1 `/health`: `{"status": "ok", "egress_ip": "[FILL-IN-PROXY-IP-1]"}`
  - Call 2 `/health`: `{"status": "ok", "egress_ip": "[FILL-IN-PROXY-IP-2]"}`

---

## d. Deployment & Secrets Management

- **Cloud Setup:** Deployed on **AWS Lambda (Python 3.12)** behind **AWS API Gateway HTTP API (v2)** (`template.yaml` / `scripts/package_lambda.sh`), exposing only `GET /search` and `GET /health`.
- **Secrets Safety:** Proxy credentials are never committed (`.gitignore` excludes `.env`; `.env.example` contains only placeholders). In AWS, `PROXY_URLS` is stored in **AWS Secrets Manager** (`PROXY_SECRET_ARN`) and fetched lazily with IAM least-privilege (`secretsmanager:GetSecretValue`) and container-level caching.

---

## e. Limitations & Future Improvements

- **Upstream Coupling:** Relies on TMview's internal SPA JSON endpoint and F5 ASM cookie priming; if TMview alters its payload contract or adds a JS/CAPTCHA challenge, the client would require updating.
- **Latency:** Because live data is fetched per request without caching, each `/search` call incurs one cookie-priming `GET`, a `300 ms` politeness delay, one search `POST`, and one `api.ipify.org` check through the proxy (~1.5–3s).
- **Datacenter Proxy Resilience & State:** Free datacenter proxies can be rate-limited under heavier load; with more time I would move to sticky residential proxies, store rotation state in DynamoDB/Redis across Lambda instances instead of per-container memory, and add structured CloudWatch alarms for upstream WAF rejection spikes.
