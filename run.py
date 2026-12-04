"""Convenience launcher.

Run ``python run.py`` to start the StudyMate AI server at http://127.0.0.1:8000
"""

from __future__ import annotations

import os

import uvicorn

if __name__ == "__main__":
    # Locally this serves http://127.0.0.1:8000.
    # On a hosting platform, HOST/PORT are provided as environment variables.
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("app.main:app", host=host, port=port, reload=False)
