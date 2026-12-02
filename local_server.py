"""Local HTTP server for testing the Lambda handler before deploying to AWS."""

from __future__ import annotations

import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from app.handler import lambda_handler


class LocalLambdaHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        flat_params = {k: v[-1] for k, v in parse_qs(parsed.query).items() if v}

        event = {
            "requestContext": {"http": {"method": "GET"}},
            "rawPath": parsed.path,
            "queryStringParameters": flat_params or None,
        }
        result = lambda_handler(event)

        body = result.get("body", "").encode("utf-8")
        self.send_response(int(result.get("statusCode", 500)))
        for header_name, header_value in result.get("headers", {}).items():
            self.send_header(header_name, header_value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        print(f"[local] {self.address_string()} - {format % args}")


def main() -> None:
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("127.0.0.1", port), LocalLambdaHandler)
    print(f"Serving TMview Live Data Bridge at http://127.0.0.1:{port}")
    print("  GET /health")
    print("  GET /search?q=nike&page=1")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        server.server_close()


if __name__ == "__main__":
    main()
