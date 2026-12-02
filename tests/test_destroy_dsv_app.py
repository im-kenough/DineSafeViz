"""infra/ansible/dsv/playbooks/destroy-dsv-app.yml: ask first, then purge in order.

Plain text checks: the CI test env has no PyYAML.
"""
import os

from helpers import ROOT

PLAYBOOK = os.path.join(ROOT, "infra", "ansible", "dsv", "playbooks", "destroy-dsv-app.yml")


def read_playbook():
    with open(PLAYBOOK, encoding="utf-8") as f:
        return f.read()


def tasks():
    """Each task's text, in order (one task per "    - name:" under tasks:)."""
    _, _, body = read_playbook().partition("\n  tasks:\n")
    return ["- name:" + part for part in body.split("\n    - name:")[1:]]


def index_of(needle):
    hits = [i for i, task in enumerate(tasks()) if needle in task]
    assert hits, f"no task with {needle!r}"
    return hits[0]


def test_playbook_is_one_play_on_every_host():
    text = read_playbook()
    assert text.count("\n- name:") == 1
    assert "\n  hosts: all\n" in text


def test_playbook_asks_for_the_env_name_before_removing_anything():
    pause = index_of("ansible.builtin.pause:")
    check = index_of("ansible.builtin.assert:")
    assert "user_input" in tasks()[check] and "== dsv_env" in tasks()[check]
    assert pause < check < index_of("docker")


def test_playbook_removes_containers_then_volumes_then_images_then_the_checkout():
    assert (index_of("docker, rm, --force")
            < index_of("docker volume prune --all --force")
            < index_of("docker system prune --all --force")
            < index_of("state: absent"))
    assert 'path: "{{ dsv_repo_dir }}"' in tasks()[index_of("state: absent")]


def test_playbook_skips_container_removal_when_there_are_none():
    """A second run, or a run after a failed first deploy, has no containers."""
    remove = tasks()[index_of("docker, rm, --force")]
    assert 'loop: "{{ dsv_containers.stdout_lines }}"' in remove  # empty list: task skipped


def test_playbook_does_not_need_the_compose_files():
    """A broken checkout must not stop the purge."""
    assert not any("compose" in task for task in tasks())
