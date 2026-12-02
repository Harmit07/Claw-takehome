# TMview Live Data Bridge - Write-Up

Live endpoints:
- Health: https://bedejdv8g1.execute-api.ap-southeast-2.amazonaws.com/health
- Search: https://bedejdv8g1.execute-api.ap-southeast-2.amazonaws.com/search?q=nike&page=1

## a. How I found the data endpoint

When I opened `https://www.tmdn.org/tmview/`, a plain GET only returned a tiny 531-byte HTML page with `<div id="main"></div>` and bundled JS files, with no trademark results in it. Checking the frontend requests and bundle when searching for `nike` showed that it makes two calls:

1. First, a GET to `https://www.tmdn.org/tmview/` sets session cookies (`traefik_persistence`, `TS01919f74`, `TS0fbbc5f3027`) used by their edge proxy / F5 WAF.
2. Then the search results come from:
   - Method & URL: `POST https://www.tmdn.org/tmview/api/search/results?translate=true`
   - Headers: `Accept: application/json`, `Content-Type: application/json; charset=utf-8`, `Origin: https://www.tmdn.org`, `Referer: https://www.tmdn.org/tmview/`, a browser `User-Agent`, plus `X-XSRF-Token` if an `XSRF-TOKEN` cookie is set.
   - Body:
     ```json
     {
       "page": "1",
       "pageSize": "30",
       "criteria": "C",
       "basicSearch": "nike"
     }
     ```

The response JSON has `totalResults` and a `tradeMarks` array with `tmName`, `tmOffice`, `tradeMarkStatus`, `applicationNumber`, `niceClass`, `applicantName`, `applicationDate`, `ST13`, and `tmOfficeURL`.

## b. What broke first and how I fixed it

1. Request Rejected HTML instead of JSON:
   When I sent a direct `POST` to `/tmview/api/search/results?translate=true` without cookies or browser headers, the server still returned status `200`, but the body was an HTML page saying `Request Rejected` (from F5 BIG-IP ASM). That would break `response.json()`.
   Fix: Before every search, my code opens a fresh `requests.Session` (with `trust_env=False`), first calls `GET /tmview/` to pick up the cookies, waits `300 ms` so it doesn't hit the site too fast, sends the `Origin`, `Referer`, and `User-Agent` headers, and checks if `"Request Rejected"` appears in the response text.

2. Field format differences & pagination:
   TMview returns `applicantName` as a list (like `["NIKE INNOVATE C.V."]`) instead of a single string, and `applicationDate` as a full timestamp (`"2002-01-10T12:00:00.000Z"`). Also the payload expects `"page"` and `"pageSize"` as strings.
   Fix: In `map_tmview_item()`, I join `applicantName` into a string, slice `applicationDate` to `YYYY-MM-DD`, convert `niceClass` to ints, add a fallback `source_url` from `ST13` if `tmOfficeURL` is missing, and pass `page` (default `1`) as a string in the POST body.

## c. Proxy and rotation

- What I used & why: I used 3 HTTP proxies from Webshare (`PROXY_URLS`) instead of letting AWS Lambda call TMview directly, since cloud datacenter IPs can get blocked by WAF rules and traffic has to exit through a configured proxy.
- Rotation strategy: `ProxyRotator` loads the proxy list, picks a random starting index on Lambda cold start (so cold starts don't always hit the same first proxy), and rotates round-robin with a thread lock on every next call. On `/search`, the exact same chosen proxy is used for both TMview and `api.ipify.org`, so `egress_ip` matches the IP TMview actually saw. There is no fallback to direct AWS IP (`503` if no proxy is set).
- Evidence from my live `/health` endpoint:
  - Call 1: `{"status": "ok", "egress_ip": "38.154.185.97"}`
  - Call 2: `{"status": "ok", "egress_ip": "198.23.243.226"}`

## d. Deployment and secrets

- Setup: Packaged the Python 3.12 code + `requests` into a Linux x86_64 Lambda zip (`scripts/package_lambda.sh`) and connected it to an AWS HTTP API Gateway with `GET /health` and `GET /search`.
- Secrets: `.env`, `dist/`, and `build/` are in `.gitignore`, so no proxy credentials are in GitHub. On AWS, `PROXY_URLS` is saved in AWS Secrets Manager (`tmview-proxy-urls`), and the Lambda reads it via `PROXY_SECRET_ARN` using an IAM policy limited to `secretsmanager:GetSecretValue` on that secret only (cached per warm container).

## e. Limitations and what I would do with more time

- It depends on TMview's internal endpoint and cookie check, so if TMview changes its API format or adds a captcha later, the scraper would stop working until updated.
- Because nothing is cached and every `/search` call runs a cookie GET, a 300 ms wait, a search POST, and an `api.ipify.org` check through the proxy, each request takes around 1.5 to 3 seconds.
- Free datacenter proxies can get rate-limited under heavier traffic, and the round-robin counter resets whenever AWS starts a new Lambda container.
- With more time, I would use a larger or residential proxy pool so requests are less likely to get blocked, add cleaner error logs for timeouts/blocks in CloudWatch, and finish automating deployment with AWS SAM (`template.yaml`).
