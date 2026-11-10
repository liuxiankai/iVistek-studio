"""Release safety and worker dispatch, independent of a native compiler."""

import importlib.util
import sys
from types import SimpleNamespace

import pytest
from filelock import FileLock, Timeout
from ivistek_runtime import execution


@pytest.fixture
def builder(root):
    spec = importlib.util.spec_from_file_location(
        "build_release", root / "shared/tools/build_release.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_worker_commands_preserve_paths_and_use_compiled_executable(monkeypatch):
    assert execution.worker_command("example.worker", "--worker", "path with spaces") == [
        sys.executable,
        "-u",
        "-m",
        "example.worker",
        "path with spaces",
    ]
    monkeypatch.setattr(execution, "__compiled__", object(), raising=False)
    assert execution.worker_command("example.worker", "--worker", "path with spaces") == [
        sys.executable,
        "--worker",
        "path with spaces",
    ]


@pytest.mark.parametrize(
    "role,switch,module",
    [
        ("station", "--capture-worker", "ivistek_station.capture_worker"),
        ("trainer", "--worker", "ivistek_trainer.worker"),
    ],
)
def test_entry_dispatches_worker_before_service(builder, monkeypatch, role, switch, module):
    calls = []
    monkeypatch.setitem(
        sys.modules, module, SimpleNamespace(main=lambda: calls.append(sys.argv[:]) or 42)
    )
    monkeypatch.setattr(sys, "argv", ["compiled.exe", switch, "job with spaces"])
    scope = {"__name__": "test_wrapper"}
    exec(compile(builder.entry_source(role), "entry.py", "exec"), scope)
    assert scope["main"]() == 42
    assert calls == [["compiled.exe", "job with spaces"]]


@pytest.mark.parametrize(
    "name",
    [
        "business.py",
        "business.PYC",
        "debug.pdb",
        "app.js.map",
        ".env.production",
        "credentials.json",
        "key.pfx",
    ],
)
def test_artifact_audit_rejects_source_and_secrets(builder, tmp_path, name):
    (tmp_path / name).write_bytes(b"not distributable")
    with pytest.raises(RuntimeError, match="forbidden"):
        builder.audit(tmp_path)


def test_audit_allows_public_ca_but_rejects_private_key(builder, tmp_path):
    ca = tmp_path / "cacert.pem"
    ca.write_text("-----BEGIN CERTIFICATE-----\npublic\n-----END CERTIFICATE-----")
    files = builder.audit(tmp_path)
    assert files["cacert.pem"]["size"] == ca.stat().st_size
    ca.write_text("-----BEGIN RSA PRIVATE KEY-----\nprivate")
    with pytest.raises(RuntimeError, match="private key"):
        builder.audit(tmp_path)


def test_failed_copy_leaves_no_published_release(builder, tmp_path, monkeypatch):
    source, target = tmp_path / "source", tmp_path / "releases/v1"
    source.mkdir()
    (source / "app.exe").write_bytes(b"binary")

    def fail(source, destination):
        destination.mkdir()
        (destination / "partial").write_bytes(b"partial")
        raise OSError("disk full")

    monkeypatch.setattr(builder.shutil, "copytree", fail)
    with pytest.raises(OSError, match="disk full"):
        builder.publish(source, target)
    assert not target.exists()
    assert list(target.parent.iterdir()) == []


def test_publish_refuses_overwrite(builder, tmp_path):
    source, target = tmp_path / "source", tmp_path / "releases/v1"
    source.mkdir()
    (source / "app.exe").write_bytes(b"binary")
    builder.publish(source, target)
    with pytest.raises(FileExistsError):
        builder.publish(source, target)
    assert (target / "app.exe").read_bytes() == b"binary"
    assert list(target.parent.iterdir()) == [target]


def test_metadata_omits_editable_paths_and_preserves_plugin_entrypoints(builder, tmp_path):
    builder.stage_metadata(tmp_path, ["ivistek-scene-detection"])
    directory = next(tmp_path.iterdir())
    assert "object_detection" in (directory / "entry_points.txt").read_text()
    assert not (directory / "direct_url.json").exists()
    assert not list(tmp_path.rglob("*.pth"))


@pytest.mark.parametrize(
    "version", ["../outside", "..", "a/b", "a\\b", "", "a" * 65, "NUL", "COM1.txt", "pilot."]
)
def test_invalid_version_fails_before_build(builder, version):
    with pytest.raises(ValueError, match="version"):
        builder.build("station", version, engine=False, jobs=1, compiler="auto")


def test_same_role_build_is_exclusive(builder, tmp_path, monkeypatch):
    monkeypatch.setattr(builder, "ROOT", tmp_path)
    directory = tmp_path / "station/var/build/pilot"
    directory.mkdir(parents=True)
    with FileLock(directory / "station.lock", timeout=0), pytest.raises(Timeout):
        builder.build("station", "pilot", engine=False, jobs=1, compiler="auto")


def test_manifest_is_not_hashed_again_during_finalization_retry(builder, tmp_path):
    (tmp_path / "app.exe").write_bytes(b"binary")
    (tmp_path / "release.json").write_text('{"old": true}')
    assert set(builder.audit(tmp_path)) == {"app.exe"}


def test_cleanup_cannot_escape_build_directory(builder, tmp_path):
    owner = tmp_path / "build"
    outside = tmp_path / "user-data"
    owner.mkdir()
    outside.mkdir()
    (outside / "keep.txt").write_text("preserve")
    for path in (outside, owner):
        with pytest.raises(RuntimeError):
            builder.clear_output(path, owner)
    assert (outside / "keep.txt").read_text() == "preserve"


def test_unvalidated_full_engine_build_is_not_advertised_as_available(builder):
    with pytest.raises(ValueError, match="suspended"):
        builder.build("trainer", "pilot", engine=True, jobs=4, compiler="auto")
