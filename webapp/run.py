"""Run the local API; never expose it on a LAN interface."""
from pathlib import Path

import uvicorn
from webapp.api import create_app


if __name__ == "__main__":
    catalog_root = Path(__file__).resolve().parents[1]
    uvicorn.run(create_app(catalog_root=catalog_root), host="127.0.0.1", port=8765, log_level="info")
