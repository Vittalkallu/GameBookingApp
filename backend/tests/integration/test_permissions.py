"""Role-based access control and tenant isolation."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi import APIRouter, Depends
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.deps import FacilityAccess, require_facility_role
from app.modules.audit.models import AuditLog
from app.modules.facilities.models import FacilityRole
from tests.conftest import API, PASSWORD, login


@pytest.fixture
def app(app):  # type: ignore[no-untyped-def]
    """Mount probe routes that exercise the facility-role dependency."""
    probe = APIRouter(prefix=f"{API}/_probe/facilities/{{facility_id}}")

    @probe.get("/manager-only")
    async def manager_only(
        access: FacilityAccess = Depends(require_facility_role(FacilityRole.MANAGER)),
    ) -> dict[str, str]:
        return {"facility_id": str(access.facility_id), "role": access.role.value}

    @probe.get("/any-member")
    async def any_member(
        access: FacilityAccess = Depends(require_facility_role()),
    ) -> dict[str, str]:
        return {"facility_id": str(access.facility_id), "role": access.role.value}

    app.include_router(probe)
    return app


async def test_anonymous_is_rejected(client: AsyncClient) -> None:
    assert (await client.get(f"{API}/me")).status_code == 401
    assert (await client.get(f"{API}/admin/users")).status_code == 401


async def test_player_cannot_use_admin(client: AsyncClient, make_user) -> None:
    await login(client, await make_user())
    r = await client.get(f"{API}/admin/users")
    assert r.status_code == 403


async def test_owner_needs_mfa(client: AsyncClient, make_user) -> None:
    owner = await make_user(owner=True)
    body = await login(client, owner)
    assert body["user"]["mfa_enrollment_required"] is True  # type: ignore[index]
    r = await client.get(f"{API}/admin/users")
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "mfa_enrollment_required"


async def test_owner_with_mfa_can_list_users(client: AsyncClient, make_user) -> None:
    owner = await make_user(owner=True, mfa=True)
    await login(client, owner)
    r = await client.get(f"{API}/admin/users", params={"q": owner.email})
    assert r.status_code == 200
    assert r.json()["total"] == 1


async def test_manager_isolation_between_facilities(
    client: AsyncClient, make_user, make_facility, add_member
) -> None:
    a = await make_facility("Alpha Courts")
    b = await make_facility("Bravo Courts")
    a_id, b_id = a.id, b.id
    manager_a = await make_user(mfa=True)
    await add_member(a, manager_a.user, FacilityRole.MANAGER)
    await login(client, manager_a)

    r = await client.get(f"{API}/_probe/facilities/{a_id}/manager-only")
    assert r.status_code == 200
    # Another facility's data is invisible, not merely forbidden.
    r = await client.get(f"{API}/_probe/facilities/{b_id}/manager-only")
    assert r.status_code == 404
    r = await client.get(f"{API}/_probe/facilities/{b_id}/any-member")
    assert r.status_code == 404


async def test_staff_cannot_use_manager_routes(
    client: AsyncClient, make_user, make_facility, add_member
) -> None:
    f = await make_facility()
    f_id = f.id
    staff = await make_user()
    await add_member(f, staff.user, FacilityRole.STAFF)
    await login(client, staff)
    assert (await client.get(f"{API}/_probe/facilities/{f_id}/any-member")).status_code == 200
    r = await client.get(f"{API}/_probe/facilities/{f_id}/manager-only")
    assert r.status_code == 403


async def test_manager_without_mfa_is_blocked(
    client: AsyncClient, make_user, make_facility, add_member
) -> None:
    f = await make_facility()
    f_id = f.id
    manager = await make_user()
    await add_member(f, manager.user, FacilityRole.MANAGER)
    body = await login(client, manager)
    assert body["user"]["mfa_enrollment_required"] is True  # type: ignore[index]
    assert body["user"]["facility_roles"][0]["role"] == "manager"  # type: ignore[index]
    r = await client.get(f"{API}/_probe/facilities/{f_id}/manager-only")
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "mfa_enrollment_required"


async def test_owner_suspends_user(
    client: AsyncClient, new_client, make_user, db: AsyncSession, frozen_clock: FrozenClock
) -> None:
    owner = await make_user(owner=True, mfa=True)
    player = await make_user()
    player_client = await new_client()
    await login(player_client, player)
    await login(client, owner)

    r = await client.post(
        f"{API}/admin/users/{player.id}/suspend", json={"reason": "Abusive behaviour"}
    )
    assert r.status_code == 200 and r.json()["status"] == "suspended"
    assert (await player_client.get(f"{API}/me")).status_code == 401
    r = await player_client.post(
        f"{API}/auth/login", json={"email": player.email, "password": PASSWORD}
    )
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "account_suspended"

    entry = await db.scalar(select(AuditLog).where(AuditLog.action == "user.suspended"))
    assert entry is not None and entry.actor_user_id == owner.id

    # Owners can't suspend themselves.
    r = await client.post(f"{API}/admin/users/{owner.id}/suspend", json={"reason": "oops"})
    assert r.status_code == 400

    frozen_clock.advance(timedelta(seconds=1))
    r = await client.post(f"{API}/admin/users/{player.id}/reactivate")
    assert r.status_code == 200
    r = await player_client.post(
        f"{API}/auth/login", json={"email": player.email, "password": PASSWORD}
    )
    assert r.status_code == 200
