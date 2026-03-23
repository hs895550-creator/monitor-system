import os


def _run_server() -> int:
    import uvicorn

    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(
        "server.main:app",
        host="0.0.0.0",
        port=port,
        reload=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(_run_server())
