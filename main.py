"""Entry point: `uvicorn main:app`. The code lives in the goldapi/ package."""

from goldapi.api import create_app

app = create_app()
