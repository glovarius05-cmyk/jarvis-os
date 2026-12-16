"""Isolated, loopback-only Personal browser fixture, never an installer or production server."""
import argparse
import json
import os
import sys
from dataclasses import replace
from pathlib import Path


def offline(event, args):
    if event in {"socket.connect", "socket.getaddrinfo"}:
        raise OSError("Outgoing connections disabled in Personal row QA")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="NEW output directory (refuses existing paths)")
    parser.add_argument("dist", type=Path, help="freshly built dashboard directory")
    parser.add_argument("--backend", type=Path, default=Path(__file__).resolve().parents[1] / "backend")
    parser.add_argument("--port", type=int, default=17937)
    parser.add_argument("--mock-google", action="store_true", help="synthetic account and intercepted Sheets HTTP only")
    parser.add_argument("--workbench", action="store_true", help="include only fictional workbench notes")
    args = parser.parse_args()
    dist = args.dist.resolve(strict=True)
    if not (dist / "index.html").is_file():
        parser.error("Build the dashboard first")
    os.umask(0o077)
    directory = args.directory.resolve()
    directory.mkdir(mode=0o700, exist_ok=False)
    (directory / "home").mkdir()
    cache = os.environ.get("HF_HOME", str(Path.home() / ".cache" / "huggingface"))
    paths = os.environ.get("PATH", "/usr/bin:/bin")
    tessdata = os.environ.get("JARVIS_TESSDATA_DIR")
    os.environ.clear()
    if tessdata:
        os.environ["JARVIS_TESSDATA_DIR"] = tessdata
    os.environ.update(
        PATH=paths, HOME=str(directory / "home"), HF_HOME=cache,
        HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", PYTHON_DOTENV_DISABLED="1",
        JARVIS_STATE_DIR=str(directory / "state"), JARVIS_BRAINS_DIR=str(directory / "brains"),
        JARVIS_DISABLE_COMPOSIO="1", JARVIS_PORT=str(args.port),
    )
    sys.addaudithook(offline)
    sys.path.insert(0, str(args.backend.resolve(strict=True)))
    import httpx
    import uvicorn
    from app.integrations.models import AccountStatus, ConnectedAccount
    from app.main import app, create_app

    container = app.state.container
    container.paths = replace(container.paths, dashboard_dist_dir=dist)
    container.settings.update({"onboarding_completed": True})
    if args.mock_google:
        container.settings.update({"approval": {"require_for_write_tools": True}})
        def capture(request):
            if request.method == "GET":
                assert request.url.host == "sheets.googleapis.com"
                assert request.url.path.endswith("/QA-test-id/values/'Пример'!A1:D1")
                return httpx.Response(200, json={
                    "range": "Пример!A1:D1", "values": [["Клиент", "Дата", "Сумма", "Валюта"]],
                })
            assert request.method == "POST" and request.url.host == "sheets.googleapis.com"
            assert request.url.params["valueInputOption"] == "RAW"
            assert request.url.path.endswith("/QA-test-id/values/'Пример'!A:D:append")
            with (directory / "mock.jsonl").open("a") as log:
                log.write(json.dumps(json.loads(request.content)) + "\n")
            return httpx.Response(200, json={"updates": {"updatedRows": 1, "updatedCells": 4, "updatedRange": "Пример!A2:D2"}})

        service = container.integrations
        service.storage.save_account(ConnectedAccount(
            "test-qa", "google_sheets", "qa@example.invalid", status=AccountStatus.CONNECTED,
            scopes=["https://www.googleapis.com/auth/spreadsheets"],
        ))
        service.storage.save_credentials("test-qa", access_token="synthetic-only")
        service.registry.get_provider("google_sheets")._http_transport = httpx.MockTransport(capture)

    if args.workbench:
        from personal_workbench_fixtures import WORKBENCH_NOTES

        for title, content in WORKBENCH_NOTES.items():
            container.vaults.create_personal_note("Brain Default", title, content)

    application = create_app(container, enable_scheduler=False)
    marker = os.urandom(16).hex()
    (directory / "fixture.json").write_text(json.dumps({
        "port": args.port, "marker": marker, "mock": args.mock_google, "workbench": args.workbench,
    }))

    @application.middleware("http")
    async def mark_synthetic_run(request, call_next):
        response = await call_next(request)
        response.headers["X-Personal-Row-QA"] = marker
        return response

    print(f"Synthetic only: {directory}. Stop with Ctrl+C.", flush=True)
    uvicorn.run(application, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
