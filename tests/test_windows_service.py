import asyncio

import httpx
import pytest


SETTINGS = "/api/admin/settings/windows-service"


@pytest.fixture
def local_service(monkeypatch, tmp_path):
    import server
    from store import TaskStore

    monkeypatch.setattr(server, "store", TaskStore(str(tmp_path / "tasks.db")))
    monkeypatch.setattr(server, "_admin_auth", lambda key: None)
    monkeypatch.setattr(server, "ADMIN_SESSIONS", {
        "owner": {"role": "owner", "username": "admin"},
        "admin": {"role": "admin", "username": "other"},
    })
    monkeypatch.setattr(server.app.state, "windows_service_launcher", "serve.py", raising=False)
    monkeypatch.setattr(server.app.state, "windows_service_stopping", False, raising=False)
    return server


def test_owner_can_read_and_update_login_trigger(monkeypatch, local_service):
    state = True

    def autostart(launcher, enabled):
        nonlocal state
        assert launcher == "serve.py"
        if enabled is not None:
            state = enabled
        return state

    monkeypatch.setattr(local_service.windows_service, "login_autostart", autostart)

    async def check():
        transport = httpx.ASGITransport(app=local_service.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            assert (await client.get(SETTINGS, headers={"X-Admin-Key": "admin"})).status_code == 403
            owner = {"X-Admin-Key": "owner"}
            assert (await client.get(SETTINGS, headers=owner)).json() == {"autostart": True}
            saved = await client.patch(SETTINGS, headers=owner, json={"autostart": False})
            assert saved.json() == {"autostart": False}
            assert (await client.get(SETTINGS, headers=owner)).json() == {"autostart": False}
            local_service.app.state.windows_service_launcher = None
            assert (await client.get(SETTINGS, headers=owner)).status_code == 409

    asyncio.run(check())


def test_stop_waits_for_generation_and_rejects_new_work(monkeypatch, local_service):
    stopped = []
    monkeypatch.setattr(local_service.app.state, "windows_service_shutdown", lambda: stopped.append(True), raising=False)
    local_service.store.create_image_task("img_active", "doubao-seedream-5.5", "test image")

    async def check():
        transport = httpx.ASGITransport(app=local_service.app)
        headers = {"X-Admin-Key": "owner"}
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=headers) as client:
            assert (await client.post(SETTINGS + "/stop")).status_code == 409
            assert not stopped
            local_service.store.update_image_task("img_active", status="completed", finished_at=1)
            assert (await client.post(SETTINGS + "/stop")).json() == {"stopping": True}
            assert stopped == [True]
            assert (await client.post(SETTINGS + "/stop")).json() == {"stopping": True}
            assert stopped == [True]
            monkeypatch.setattr(local_service, "_auth", lambda key: {})
            image = await client.post("/v1/images/generations", json={"prompt": "test"})
            assert image.status_code == 503

    asyncio.run(check())
