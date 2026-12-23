"""The shared Azure checks in infra/scripts/lib.sh, with a fake az (tests/fakes)."""
from helpers import ROOT, run

LIB = ROOT / "infra" / "scripts" / "lib.sh"
APP = "00000000-0000-0000-0000-00000000000c"
SCOPE = "/subscriptions/00000000-0000-0000-0000-00000000000b"


def lib(call, env):
    """Source lib.sh and run one of its functions, like the scripts do."""
    return run(["bash", "-c", f"set -e; source '{LIB}'; {call}"], env)


def test_require_az_user_accepts_a_user(fake_env):
    env, _ = fake_env
    assert lib("require_az_user", env).returncode == 0


def test_require_az_user_refuses_a_service_principal(fake_env):
    env, _ = fake_env
    env["FAKE_AZ_USER_TYPE"] = "servicePrincipal"
    result = lib("require_az_user", env)
    assert result.returncode == 1
    assert "sign in as dsv-admin01, not a service principal" in result.stderr


def test_has_role_succeeds_when_the_role_is_assigned(fake_env):
    env, _ = fake_env
    assert lib(f"has_role sp-id {SCOPE} Reader", env).returncode == 0


def test_has_role_fails_when_the_role_is_missing(fake_env):
    env, _ = fake_env
    env["FAKE_AZ_MISSING_ROLE"] = "Reader"
    assert lib(f"has_role sp-id {SCOPE} Reader", env).returncode != 0


def test_sp_object_id_prints_the_object_id(fake_env):
    env, _ = fake_env
    result = lib(f"sp_object_id {APP}", env)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "c2e94a7b-61d8-4f05-8a3e-0d9b57e1f428"
