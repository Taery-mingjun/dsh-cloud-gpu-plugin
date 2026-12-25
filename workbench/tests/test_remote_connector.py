import json
from pathlib import Path

import pytest

from core import remote


def test_target_registration_requires_human_approval(monkeypatch, tmp_path):
    monkeypatch.setattr(remote, "_root", lambda: tmp_path)
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("example.test ssh-ed25519 AAAA\n", encoding="utf-8")
    target = {"id": "gpu-east", "host": "example.test", "user": "ubuntu",
              "known_hosts": str(known_hosts), "project_id": "p1", "account_id": "a1"}
    with pytest.raises(PermissionError):
        remote.register_target(target)
    saved = remote.register_target(target, human_approved=True)
    assert saved["approved"] is True
    assert "known_hosts" not in saved
    stored = json.loads((tmp_path / "targets.json").read_text(encoding="utf-8"))
    assert stored[0]["known_hosts"] == str(known_hosts.resolve())


def test_unknown_remote_command_is_rejected(monkeypatch, tmp_path):
    monkeypatch.setattr(remote, "_root", lambda: tmp_path)
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("example.test ssh-ed25519 AAAA\n", encoding="utf-8")
    remote.register_target({"id": "gpu-east", "host": "example.test", "user": "ubuntu",
                            "known_hosts": str(known_hosts)}, human_approved=True)
    with pytest.raises(PermissionError):
        remote.execute_readonly("gpu-east", "shell.exec", human_confirmed=True)


def test_agent_remote_command_requires_per_operation_approval(monkeypatch, tmp_path):
    monkeypatch.setattr(remote, "_root", lambda: tmp_path)
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("example.test ssh-ed25519 AAAA\n", encoding="utf-8")
    remote.register_target({"id": "gpu-east", "host": "example.test", "user": "ubuntu",
                            "known_hosts": str(known_hosts)}, human_approved=True)
    with pytest.raises(PermissionError):
        remote.execute_readonly("gpu-east", "gpu.status", agent_call=True, human_confirmed=False)
