"""Container health check (standard library only).

Checks that the API answers on the loopback address and that the dashboard
answers on its port. Exits 0 when both are up, 1 otherwise. Prints nothing
about any data.
"""
import os
import sys
import urllib.request


def ok(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            return response.status == 200
    except Exception:
        return False


if __name__ == "__main__":
    port = os.environ.get("PORT", "8501")
    api = ok("http://127.0.0.1:8000/health")
    dashboard = ok(f"http://127.0.0.1:{port}/_stcore/health")
    sys.exit(0 if (api and dashboard) else 1)
