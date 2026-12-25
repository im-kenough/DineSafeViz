"""scripts/verify-images.sh with fake docker and gh (tests/fakes)."""
import pytest

from helpers import ROOT, calls, ran, run

APP_DIGEST = "sha256:" + "a" * 64  # tests/fakes/docker prints these
PIPELINE_DIGEST = "sha256:" + "b" * 64


COMMIT = "e2aff1360330a2706f3ddf7562d0b739c073064d"


def verify(env, *args):
    return run([ROOT / "scripts/verify-images.sh", *args], env)


def test_verifies_both_images_and_prints_only_their_digests(fake_env):
    env, log = fake_env
    result = verify(env | {"FAKE_GH_OUTPUT": "Loaded digest"}, "1.2.3", COMMIT)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"app_digest={APP_DIGEST}\npipeline_digest={PIPELINE_DIGEST}\n"
    lines = calls(log)
    for image, digest in [("dsv-app", APP_DIGEST), ("dsv-pipeline", PIPELINE_DIGEST)]:
        assert any(line.endswith(f" ghcr.io/im-kenough/{image}:1.2.3") for line in lines)
        assert (f"gh attestation verify oci://ghcr.io/im-kenough/{image}@{digest} -R im-kenough/DineSafeViz"
                " --signer-workflow im-kenough/DineSafeViz/.github/workflows/ci.yml"
                f" --source-digest {COMMIT}") in lines


@pytest.mark.parametrize("problem", [
    {"FAKE_MISSING_IMAGES": "dsv-app:1.2.3"},
    {"FAKE_MISSING_IMAGES": "dsv-pipeline:1.2.3"},
    {"FAKE_NO_DIGEST": "dsv-pipeline", "FAKE_DIGEST_OUTPUT": "sha256:ABC"},
    {"FAKE_GH_UNSIGNED": "dsv-app"},
    {"FAKE_GH_UNSIGNED": "dsv-pipeline"},
])
def test_any_problem_fails_and_prints_no_digests(fake_env, problem):
    env, _ = fake_env
    result = verify(env | problem, "1.2.3", COMMIT)
    assert result.returncode != 0
    assert result.stdout == ""
    assert "dsv-" in result.stderr


@pytest.mark.parametrize("args", [(), ("1.2.3",)])
def test_needs_an_image_tag_and_a_commit(fake_env, args):
    env, log = fake_env
    assert verify(env, *args).returncode == 2
    assert not ran(calls(log), "docker")
