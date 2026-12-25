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


@pytest.mark.parametrize("path", [
    "/workspace/file\nput /tmp/secret /tmp/exfil",
    "/workspace/../secret",
    "/workspace/file\rget /etc/passwd /tmp/passwd",
    "/workspace/*.safetensors",
])
def test_remote_path_rejects_batch_injection_and_traversal(path):
    with pytest.raises(remote.RemoteError):
        remote._safe_remote_path(path)


def test_agent_cannot_execute_remote_probe_without_per_operation_approval(monkeypatch, tmp_path):
    monkeypatch.setattr(remote, "_root", lambda: tmp_path)
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("example.test ssh-ed25519 AAAA\n", encoding="utf-8")
    remote.register_target({"id": "gpu-east", "host": "example.test", "user": "ubuntu",
                            "known_hosts": str(known_hosts)}, human_approved=True)
    with pytest.raises(PermissionError):
        remote.execute_readonly("gpu-east", "gpu.status", agent_call=True, human_confirmed=False)


def test_upload_rejects_symlink_before_resolving_it(tmp_path):
    source = tmp_path / "real.bin"
    source.write_bytes(b"data")
    link = tmp_path / "link.bin"
    link.symlink_to(source)
    with pytest.raises(remote.RemoteError, match="symbolic-link"):
        remote.sftp_transfer("gpu-east", "upload", "/workspace/file.bin", str(link),
                             human_confirmed=True)


def test_download_publishes_atomically_without_overwrite(monkeypatch, tmp_path):
    local = tmp_path / "result.bin"
    monkeypatch.setattr(remote, "_get_target", lambda _target: {
        "port": 22, "known_hosts": str(tmp_path / "known_hosts"),
        "user": "ubuntu", "host": "example.test"
    })
    def fake_sftp(_target, batch, _timeout):
        import shlex
        parts = shlex.split(batch)
        assert parts[0] == "get"
        Path(parts[2]).write_bytes(b"verified-payload")
        return type("Result", (), {"returncode": 0, "stdout": "", "stderr": ""})()
    monkeypatch.setattr(remote, "_sftp", fake_sftp)
    monkeypatch.setattr(remote, "_audit", lambda _event: None)
    result = remote.sftp_transfer("gpu-east", "download", "/workspace/result.bin",
                                  str(local), human_confirmed=True)
    assert result["status"] == "READY"
    assert local.read_bytes() == b"verified-payload"
    assert result["size_bytes"] == len(b"verified-payload")
    assert len(result["sha256"]) == 64
    assert not list(tmp_path.glob(".*.cgw-part-*"))


def test_credential_vault_requires_human_approval(monkeypatch):
    from core import credential_vault as vault
    class FakeKeyring:
        def set_password(self, service, username, secret):
            self.saved = (service, username, secret)
    fake = FakeKeyring()
    monkeypatch.setattr(vault, "_keyring", lambda: (fake, "keyring.backends.SecretService"))
    with pytest.raises(PermissionError):
        vault.store("acct1", "proj1", "gpu-east", "secret-value")
    result = vault.store("acct1", "proj1", "gpu-east", "secret-value", human_confirmed=True)
    assert result["stored"] is True
    assert result["secret_returned"] is False
    assert fake.saved == ("CloudGPUWorkbench", "acct1/proj1/gpu-east", "secret-value")
    assert "secret-value" not in json.dumps(result)


def test_credential_vault_rejects_unsafe_backend(monkeypatch):
    from core import credential_vault as vault
    class FakeKeyring:
        pass
    monkeypatch.setattr(vault, "_keyring", lambda: (_ for _ in ()).throw(
        vault.VaultUnavailable("No supported OS-native secure credential backend is active")))
    with pytest.raises(vault.VaultUnavailable):
        vault.store("acct1", "proj1", "gpu-east", "secret-value", human_confirmed=True)


def test_credential_vault_scope_identifiers_are_validated(monkeypatch):
    from core import credential_vault as vault
    with pytest.raises(ValueError):
        vault.store("../other", "proj1", "gpu-east", "secret-value", human_confirmed=True)


def test_agent_cannot_store_os_credentials():
    from core.handlers import dispatch
    result = dispatch("remote.credential.store", {
        "account_id": "acct1", "project_id": "proj1",
        "target_id": "gpu-east", "secret": "secret-value"
    }, _caller="agent")
    assert result["ok"] is False


def test_agent_target_listing_hides_connection_and_scope_details(monkeypatch, tmp_path):
    from core.handlers import dispatch
    monkeypatch.setattr(remote, "_root", lambda: tmp_path)
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("example.test ssh-ed25519 AAAA\n", encoding="utf-8")
    remote.register_target({"id": "gpu-east", "host": "203.0.113.10", "user": "ubuntu",
                            "known_hosts": str(known_hosts), "project_id": "project-secret",
                            "account_id": "account-secret"}, human_approved=True)
    agent_result = dispatch("remote.target.list", _caller="agent")
    assert agent_result["ok"] is True
    agent_target = agent_result["data"][0]
    assert "host" not in agent_target
    assert "user" not in agent_target
    assert "account_id" not in agent_target
    assert "project_id" not in agent_target
    webui_result = dispatch("remote.target.list", _caller="webui")
    assert webui_result["data"][0]["host"] == "203.0.113.10"
