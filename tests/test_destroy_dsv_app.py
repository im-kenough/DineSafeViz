"""infra/ansible/dsv/playbooks/destroy-dsv-app.yml: ask first, then purge in order."""
import os

import yaml

from helpers import ROOT

PLAYBOOK = os.path.join(ROOT, "infra", "ansible", "dsv", "playbooks", "destroy-dsv-app.yml")


def load_play():
    with open(PLAYBOOK, encoding="utf-8") as f:
        plays = yaml.safe_load(f)
    assert len(plays) == 1
    return plays[0]


def task_text(task):
    """The task as one string, to find what it runs."""
    return yaml.safe_dump(task)


def index_of(tasks, needle):
    hits = [i for i, task in enumerate(tasks) if needle in task_text(task)]
    assert hits, f"no task with {needle!r}"
    return hits[0]


def test_playbook_targets_every_host():
    assert load_play()["hosts"] == "all"


def test_playbook_asks_for_the_env_name_before_removing_anything():
    tasks = load_play()["tasks"]
    pause = index_of(tasks, "ansible.builtin.pause")
    check = [i for i, task in enumerate(tasks) if "dsv_env" in task_text(task) and i > pause]
    assert check, "no task compares the input to dsv_env"
    first_removal = index_of(tasks, "docker")
    assert pause < check[0] < first_removal
    assert "ansible.builtin.assert" in tasks[check[0]] or "ansible.builtin.fail" in tasks[check[0]]


def test_playbook_removes_containers_then_volumes_then_images_then_the_checkout():
    tasks = load_play()["tasks"]
    assert (index_of(tasks, "--force")  # docker rm --force
            < index_of(tasks, "docker volume prune --all --force")
            < index_of(tasks, "docker system prune --all --force")
            < index_of(tasks, "state: absent"))
    assert "rm" in task_text(tasks[index_of(tasks, "--force")])
    assert "dsv_repo_dir" in task_text(tasks[index_of(tasks, "state: absent")])


def test_playbook_skips_container_removal_when_there_are_none():
    """A second run, or a run after a failed first deploy, has no containers."""
    tasks = load_play()["tasks"]
    remove = tasks[index_of(tasks, "--force")]
    assert remove["loop"] == "{{ dsv_containers.stdout_lines }}"  # empty list: task skipped


def test_playbook_does_not_need_the_compose_files():
    """A broken checkout must not stop the purge."""
    assert "compose" not in task_text(load_play()["tasks"])
