"""ASGI entrypoint for the authenticated challenge application."""

import os

from backend.app import app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "7860")))

