import os

import psycopg
from fastapi import FastAPI, HTTPException

app = FastAPI(title="CandorDB", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    """Check that the API process can run a simple query against PostgreSQL."""
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise HTTPException(status_code=503, detail="DATABASE_URL is not configured")

    try:
        with psycopg.connect(database_url, connect_timeout=3) as connection:
            connection.execute("SELECT 1")
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable") from exc

    return {"status": "ok", "database": "ok"}
