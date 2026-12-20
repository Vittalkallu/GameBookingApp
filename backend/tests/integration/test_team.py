"""Facility team: email invites, acceptance, removal."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.modules.facilities.models import Facility, FacilityMember, FacilityRole
from tests.conftest import API, ManagedFacility, Outbox, login


async def test_invite_and_accept(
    managed_facility, new_client, make_user, outbox: Outbox, db: AsyncSession
) -> None:
    mf: ManagedFacility = await managed_facility()
    staff = await make_user(email="new.staff@example.com")
    r = await mf.client.post(
        mf.url("/invites"), json={"email": "New.Staff@Example.com", "role": "staff"}
    )
    assert r.status_code == 201, r.text
    assert r.json()["email"] == "new.staff@example.com"
    token = await outbox.last_link("new.staff@example.com", "/invites/accept")

    team = (await mf.client.get(mf.url("/team"))).json()
    assert [i["email"] for i in team["invites"]] == ["new.staff@example.com"]
    assert [m["role"] for m in team["members"]] == ["manager"]

    staff_client = await new_client()
    await login(staff_client, staff)
    r = await staff_client.post(f"{API}/facility-invites/accept", json={"token": token})
    assert r.status_code == 200, r.text
    assert r.json() == {"facility_id": str(mf.id), "facility_name": "Test Courts", "role": "staff"}
    me = (await staff_client.get(f"{API}/me")).json()
    assert me["facility_roles"][0]["role"] == "staff"
    assert me["mfa_enrollment_required"] is False  # staff don't need MFA

    # Single use.
    r = await staff_client.post(f"{API}/facility-invites/accept", json={"token": token})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_invite"
    team = (await mf.client.get(mf.url("/team"))).json()
    assert team["invites"] == [] and len(team["members"]) == 2

    # Can't invite someone who's already on the team.
    r = await mf.client.post(mf.url("/invites"), json={"email": staff.email, "role": "manager"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_member"


async def test_invite_must_match_account_email(
    managed_facility, new_client, make_user, outbox: Outbox
) -> None:
    mf: ManagedFacility = await managed_facility()
    await mf.client.post(
        mf.url("/invites"), json={"email": "intended@example.com", "role": "manager"}
    )
    token = await outbox.last_link("intended@example.com", "/invites/accept")
    eve = await new_client()
    await login(eve, await make_user())
    r = await eve.post(f"{API}/facility-invites/accept", json={"token": token})
    assert r.status_code == 403 and r.json()["error"]["code"] == "invite_email_mismatch"


async def test_manager_invite_requires_mfa_after_joining(
    managed_facility, new_client, make_user, outbox: Outbox
) -> None:
    mf: ManagedFacility = await managed_facility()
    newbie = await make_user(email="co.manager@example.com")
    await mf.client.post(mf.url("/invites"), json={"email": newbie.email, "role": "manager"})
    token = await outbox.last_link(newbie.email, "/invites/accept")
    c = await new_client()
    await login(c, newbie)
    assert (
        await c.post(f"{API}/facility-invites/accept", json={"token": token})
    ).status_code == 200
    assert (await c.get(f"{API}/me")).json()["mfa_enrollment_required"] is True
    r = await c.get(mf.url())
    assert r.status_code == 403 and r.json()["error"]["code"] == "mfa_enrollment_required"


async def test_reinvite_replaces_and_revoke_and_expiry(
    managed_facility, new_client, make_user, outbox: Outbox, frozen_clock: FrozenClock
) -> None:
    mf: ManagedFacility = await managed_facility()
    invitee = await make_user(email="late@example.com")
    await mf.client.post(mf.url("/invites"), json={"email": invitee.email, "role": "staff"})
    old_token = await outbox.last_link(invitee.email, "/invites/accept")
    await mf.client.post(mf.url("/invites"), json={"email": invitee.email, "role": "staff"})
    new_token = await outbox.last_link(invitee.email, "/invites/accept")
    assert old_token != new_token
    assert len((await mf.client.get(mf.url("/team"))).json()["invites"]) == 1

    c = await new_client()
    await login(c, invitee)
    r = await c.post(f"{API}/facility-invites/accept", json={"token": old_token})
    assert r.status_code == 400  # replaced

    frozen_clock.advance(timedelta(days=8))
    await login(mf.client, mf.manager)  # the jump expired both sessions' access tokens
    await login(c, invitee)
    team = (await mf.client.get(mf.url("/team"))).json()
    assert team["invites"][0]["expired"] is True
    r = await c.post(f"{API}/facility-invites/accept", json={"token": new_token})
    assert r.status_code == 400  # expired

    invite_id = team["invites"][0]["id"]
    assert (await mf.client.delete(mf.url(f"/invites/{invite_id}"))).status_code == 204
    assert (await mf.client.get(mf.url("/team"))).json()["invites"] == []


async def test_remove_members_but_never_the_last_manager(
    managed_facility, make_user, add_member, db: AsyncSession
) -> None:
    mf: ManagedFacility = await managed_facility()
    mgr_id = mf.manager.id
    staff = await make_user()
    staff_id = staff.id
    facility = await db.get(Facility, mf.id)
    await add_member(facility, staff.user, FacilityRole.STAFF)

    r = await mf.client.delete(mf.url(f"/members/{mgr_id}"))
    assert r.status_code == 409 and r.json()["error"]["code"] == "last_manager"
    assert (await mf.client.delete(mf.url(f"/members/{staff_id}"))).status_code == 204
    assert (await mf.client.delete(mf.url(f"/members/{staff_id}"))).status_code == 404
    rows = (
        await db.scalars(select(FacilityMember.user_id).where(FacilityMember.facility_id == mf.id))
    ).all()
    assert list(rows) == [mgr_id]
