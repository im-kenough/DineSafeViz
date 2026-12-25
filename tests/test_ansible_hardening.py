"""Hardening role: the config files it copies to the VM, and what reloads them."""
import os

import yaml

from helpers import ROOT

HARDENING = os.path.join(ROOT, "infra", "ansible", "roles", "hardening")
TASKS = os.path.join(HARDENING, "tasks", "main.yml")
FILES = os.path.join(HARDENING, "files")
# {file in the role: (where it goes on the VM, the handler that applies it)}.
# The files without a handler are read at the next login or crash.
COPIED = {
    "90-dsv-hardening.conf": ("/etc/sysctl.d/90-dsv-hardening.conf", "Apply sysctl settings"),
    "90-dsv-nocore.conf": ("/etc/security/limits.d/90-dsv-nocore.conf", None),
    "coredump-90-dsv.conf": ("/etc/systemd/coredump.conf.d/90-dsv.conf", None),
    "90-dsv-tmout.sh": ("/etc/profile.d/90-dsv-tmout.sh", None),
    "journald-90-dsv.conf": ("/etc/systemd/journald.conf.d/90-dsv.conf", "Restart journald"),
}


def load_tasks():
    with open(TASKS, encoding="utf-8") as f:
        return yaml.safe_load(f)


def copies(tasks):
    """Each file the role copies, as (task, src, dest), looped or not."""
    for task in tasks:
        copy = task.get("ansible.builtin.copy")
        if copy:
            for item in task.get("loop", [copy]):
                yield task, item["src"], item["dest"]


def test_every_config_file_is_copied_and_applied():
    assert {src: (dest, task.get("notify")) for task, src, dest in copies(load_tasks())} == COPIED


def test_copied_files_belong_to_root_and_only_root_can_change_them():
    for task, src, _ in copies(load_tasks()):
        copy = task["ansible.builtin.copy"]
        assert (copy["owner"], copy["group"], copy["mode"]) == ("root", "root", "0644"), src


def test_drop_in_directories_are_made_before_their_files():
    tasks = load_tasks()
    made = next(i for i, task in enumerate(tasks) if task["name"] == "Create the systemd drop-in directories")
    drop_ins = [tasks.index(task) for task, _, dest in copies(tasks) if dest.startswith("/etc/systemd/")]
    assert drop_ins and min(drop_ins) > made


def test_every_copied_file_exists_in_the_role():
    for _, src, _ in copies(load_tasks()):
        assert os.path.isfile(os.path.join(FILES, src)), src
