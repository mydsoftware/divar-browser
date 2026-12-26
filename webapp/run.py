"""Run the local API; never expose it on a LAN interface."""
import uvicorn
from webapp.api import create_app


if __name__ == "__main__":
    uvicorn.run(create_app(), host="127.0.0.1", port=8765, log_level="info")
