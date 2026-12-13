"""Start the API: python -m legal_rag.api"""

import sys

import uvicorn

from legal_rag.api.app import UNAVAILABLE, create_app, open_service
from legal_rag.config import load_settings


def main() -> int:
    try:
        settings = load_settings()
        with open_service(settings) as service:
            uvicorn.run(create_app(service), host=settings.api_host, port=settings.api_port)
    except (*UNAVAILABLE, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
