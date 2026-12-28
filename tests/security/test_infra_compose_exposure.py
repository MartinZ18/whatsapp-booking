"""Deployment exposure as the repo defines it (docker-compose.yml, Dockerfile).

These checks read the files the deployment is built from; what the server and its
proxy actually do has to be checked by hand.
"""

import re

import pytest

from tests.security.conftest import REPO, compose


def _networks(service: dict) -> set[str]:
    nets = service.get("networks")
    if not nets:
        return {"default"}
    return set(nets if isinstance(nets, list) else nets.keys())


# Ways the defense could fail:
# - a service publishes "5432:5432" or "5678:5678" with no host IP, which Docker binds to 0.0.0.0
#   (and Docker's iptables rules bypass ufw);
# - the IP is written as 0.0.0.0, "::" or [::] explicitly;
# - Postgres gets a ports: entry "for debugging" and stays there.
def test_every_published_port_is_bound_to_loopback_and_postgres_publishes_nothing():
    services = compose()["services"]
    for name, service in services.items():
        for entry in service.get("ports") or []:
            assert re.fullmatch(r"127\.0\.0\.1:\d+:\d+(/tcp)?", entry), (name, entry)
    assert not services["postgres"].get("ports")


# Ways the defense could fail:
# - n8n is the most exposed container (public webhooks, editor, community nodes, Code nodes) and sits
#   on the same Docker network as Postgres, so anything that runs inside n8n can open
#   postgres:5432 directly and skip every API guard (ownership, allow-list, payment rules);
# - the database password is a literal in the compose file (and in DATABASE_URL), so it is known to
#   anyone who has read the repo and cannot be rotated without a commit.
@pytest.mark.xfail(strict=True, reason="open finding SEC-02: n8n shares the network with Postgres")
def test_n8n_cannot_reach_postgres_and_the_db_password_is_not_a_repo_literal():
    services = compose()["services"]
    shared = _networks(services["n8n"]) & _networks(services["postgres"])
    problems = []
    if shared:
        problems.append(f"n8n and postgres share network(s) {sorted(shared)}")
    pg_env = services["postgres"].get("environment") or {}
    if "POSTGRES_PASSWORD_FILE" not in pg_env and not str(pg_env.get("POSTGRES_PASSWORD", "")).startswith("${"):
        problems.append("POSTGRES_PASSWORD is a literal in docker-compose.yml")
    db_url = str((services["api"].get("environment") or {}).get("DATABASE_URL", ""))
    if re.search(r"://[^:/@]+:[^$@][^@]*@", db_url):
        problems.append("DATABASE_URL embeds a literal password")
    assert not problems, problems


# Ways the defense could fail:
# - n8n keeps execution data for failed runs by default (EXECUTIONS_DATA_SAVE_ON_ERROR=all), and an
#   execution holds the WhatsApp text in every node's input/output: health data at rest (Ley 25.326),
#   exactly what EXECUTIONS_DATA_SAVE_ON_SUCCESS=none was meant to avoid;
# - manual test executions are saved too.
@pytest.mark.xfail(strict=True, reason="open finding SEC-03: failed n8n executions keep the message text")
def test_n8n_never_persists_message_text_in_execution_logs():
    env = compose()["services"]["n8n"].get("environment") or {}
    for var in ("EXECUTIONS_DATA_SAVE_ON_SUCCESS", "EXECUTIONS_DATA_SAVE_ON_ERROR"):
        assert env.get(var) == "none", (var, env.get(var))
    assert str(env.get("EXECUTIONS_DATA_SAVE_MANUAL_EXECUTIONS", "")).lower() == "false"


# Ways the defense could fail:
# - a container escape or RCE in n8n/api runs as root with every Linux capability;
# - no no-new-privileges, no read-only root fs, no memory/pids limits: one runaway workflow or
#   request flood takes the whole host down;
# - image tags float (postgres:16), so a rebuild silently pulls a different image.
@pytest.mark.xfail(strict=True, reason="open finding SEC-08: containers are not hardened")
def test_containers_drop_privileges_and_pin_images():
    services = compose()["services"]
    problems = []
    for name, service in services.items():
        if "ALL" not in (service.get("cap_drop") or []):
            problems.append(f"{name}: no cap_drop: [ALL]")
        if "no-new-privileges:true" not in (service.get("security_opt") or []):
            problems.append(f"{name}: no security_opt no-new-privileges")
        if not (service.get("mem_limit") or service.get("deploy")):
            problems.append(f"{name}: no memory limit")
        image = service.get("image")
        if image and "@sha256:" not in image and not re.search(r":\d+\.\d+\.\d+$", image):
            problems.append(f"{name}: image {image} is not pinned to a patch version or digest")
    assert not problems, problems


# Ways the defense could fail: the API image runs as root, or as a user created after USER.
def test_api_image_runs_as_an_unprivileged_user():
    dockerfile = (REPO / "Dockerfile").read_text(encoding="utf-8")
    users = re.findall(r"^USER\s+(\S+)", dockerfile, flags=re.M)
    assert users and users[-1] not in ("root", "0")
    assert dockerfile.index("USER") < dockerfile.index("CMD")
