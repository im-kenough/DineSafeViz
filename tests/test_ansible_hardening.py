"""Hardening role: the three no-notify config files are copied by one looped task."""
import os

import yaml

from helpers import ROOT

HARDENING = os.path.join(ROOT, "infra", "ansible", "roles", "hardening")
TASKS = os.path.join(HARDENING, "tasks", "main.yml")
FILES = os.path.join(HARDENING, "files")
LOOPED_FILES = [
    ("90-dsv-nocore.conf", "/etc/security/limits.d/90-dsv-nocore.conf"),
    ("coredump-90-dsv.conf", "/etc/systemd/coredump.conf.d/90-dsv.conf"),
    ("90-dsv-tmout.sh", "/etc/profile.d/90-dsv-tmout.sh"),
]


def load_tasks():
    with open(TASKS, encoding="utf-8") as f:
        return yaml.safe_load(f)


def copy_tasks(tasks):
    return [t for t in tasks if "ansible.builtin.copy" in t]


def looped_copy_tasks(tasks):
    return [t for t in copy_tasks(tasks) if "loop" in t]


# ---------------------------------------------------------------- looped copy task

def test_one_looped_copy_task_with_the_three_files():
    looped = looped_copy_tasks(load_tasks())
    assert len(looped) == 1
    task = looped[0]
    assert task["ansible.builtin.copy"]["src"] == "{{ item.src }}"
    assert task["ansible.builtin.copy"]["dest"] == "{{ item.dest }}"
    assert [(i["src"], i["dest"]) for i in task["loop"]] == LOOPED_FILES


def test_looped_copy_task_is_root_owned_0644_without_notify():
    task = looped_copy_tasks(load_tasks())[0]
    copy = task["ansible.builtin.copy"]
    assert (copy["owner"], copy["group"], copy["mode"]) == ("root", "root", "0644")
    assert "notify" not in task


def test_looped_copy_task_comes_after_the_drop_in_directories():
    tasks = load_tasks()
    names = [t["name"] for t in tasks]
    looped = looped_copy_tasks(tasks)[0]
    assert names.index(looped["name"]) > names.index("Create the systemd drop-in directories")


# ---------------------------------------------------------------- other copy tasks

def test_other_copy_tasks_keep_their_notify_and_skip_the_looped_files():
    others = [t for t in copy_tasks(load_tasks()) if "loop" not in t]
    looped_srcs = {src for src, _ in LOOPED_FILES}
    assert not looped_srcs & {t["ansible.builtin.copy"]["src"] for t in others}
    notify_by_src = {t["ansible.builtin.copy"]["src"]: t.get("notify") for t in others}
    assert notify_by_src["90-dsv-hardening.conf"] == "Apply sysctl settings"
    assert notify_by_src["journald-90-dsv.conf"] == "Restart journald"


def test_every_copy_src_exists_in_the_role_files():
    srcs = []
    for task in copy_tasks(load_tasks()):
        if "loop" in task:
            srcs += [item["src"] for item in task["loop"]]
        else:
            srcs.append(task["ansible.builtin.copy"]["src"])
    for src in srcs:
        assert os.path.isfile(os.path.join(FILES, src)), src
