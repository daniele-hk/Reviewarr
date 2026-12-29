"""0.8.13 (hardening): wrong invite links count per address only, like the setup code. With the shared counter,
ten made-up links from ten addresses stopped every real invitee for 15 minutes."""
from conftest import login, new_client, post
from reviewarr import auth, invites

WRONG = "y" * 43


def _from(c, path, body, ip):
    return c.post(path, json=body, headers={"X-CSRF-Token": c.csrf}, environ_base={"REMOTE_ADDR": ip})


def test_made_up_links_from_many_addresses_do_not_stop_the_real_invitee(client):
    post(client, "/api/users", {"username": "guest", "password": "Passw0rd!x", "role": "user"})
    token = invites.create("guest", "owner")
    anon = new_client(client)
    for i in range(60):   # 60 addresses, a few wrong links each (the attack seen in the audit needed 10)
        for path in ("/api/auth/invite/check", "/api/auth/invite"):
            _from(anon, path, {"token": WRONG, "password": "Passw0rd!x"}, "203.0.113.%d" % (i + 1))
    real = new_client(client)
    r = _from(real, "/api/auth/invite/check", {"token": token}, "198.51.100.7")
    assert r.status_code == 200 and r.json == {"ok": True, "username": "guest"}
    r = _from(real, "/api/auth/invite", {"token": token, "password": "New-secret-77!"}, "198.51.100.7")
    assert r.json["ok"], r.json
    assert login(new_client(client), "guest", "New-secret-77!").json["ok"]


def test_one_address_guessing_links_is_still_slowed_down(client):
    anon = new_client(client)
    codes = [_from(anon, "/api/auth/invite/check", {"token": WRONG}, "203.0.113.50").status_code for _ in range(8)]
    assert codes[:auth.PAIR_MAX] == [404] * auth.PAIR_MAX and set(codes[auth.PAIR_MAX:]) == {429}
    # that address waits for the right link too (it may be the same person mistyping)...
    token = invites.create("owner", "owner")
    assert _from(anon, "/api/auth/invite/check", {"token": token}, "203.0.113.50").status_code == 429
    # ...while any other address is not affected
    assert _from(anon, "/api/auth/invite/check", {"token": token}, "203.0.113.51").json["ok"]


def test_invite_failures_never_use_a_shared_counter():
    from flask import Flask
    with Flask(__name__).test_request_context(environ_base={"REMOTE_ADDR": "203.0.113.9"}):
        keys, _ = auth._keys("(invite)")
    assert not any(k[0] == "u" for k, _n, _w in keys)            # no counter shared by every address
    assert {k[0] for k, _n, _w in keys} == {"a", "p"}            # the address, and the address on invite links


def test_invite_tokens_cannot_be_guessed():
    t = invites.create("owner", "owner")
    assert len(t) >= 43 and invites.TOKEN_RE.fullmatch(t)        # 32 random bytes: per-address limits are enough
