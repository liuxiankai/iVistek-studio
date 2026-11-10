"""Official dependency selection and native business package boundaries."""

import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from ivistek_runtime import execution


@pytest.fixture
def bundle(root, monkeypatch):
    monkeypatch.syspath_prepend(str(root / "shared/tools"))
    return importlib.import_module("build_bundle")


def test_native_module_workers_use_bundled_python_and_launcher(monkeypatch):
    monkeypatch.setattr(
        sys, "_ivistek_worker_entry", "D:/release with spaces/launch.py", raising=False
    )
    monkeypatch.setattr(execution, "__compiled__", object(), raising=False)
    assert execution.worker_command("ivistek_trainer.worker", "--worker", "job directory") == [
        sys.executable,
        "-I",
        "-B",
        "D:/release with spaces/launch.py",
        "ivistek_trainer.worker",
        "job directory",
    ]


def test_native_launcher_accepts_worker_without_return_value(monkeypatch):
    from ivistek_runtime import launcher

    calls = []
    monkeypatch.setattr(sys, "argv", ["launch.py", "ivistek_trainer.worker", "job"])
    monkeypatch.setattr(
        launcher.importlib,
        "import_module",
        lambda name: SimpleNamespace(main=lambda: calls.append((name, sys.argv[:]))),
    )
    assert launcher.main() == 0
    assert calls == [("ivistek_trainer.worker", ["launch.py", "job"])]


def test_dependency_closure_respects_extras_markers_and_versions(bundle, monkeypatch):
    runtime = importlib.import_module("bundle_runtime")
    distributions = {
        "root": SimpleNamespace(
            version="1.0",
            requires=[
                'extra-lib>=2; extra == "engine"',
                "common>=1",
                'linux-only; sys_platform == "linux"',
            ],
        ),
        "common": SimpleNamespace(version="1.0", requires=["root"]),
        "extra-lib": SimpleNamespace(version="2.1", requires=[]),
    }
    monkeypatch.setattr(runtime.metadata, "distribution", lambda name: distributions[name])
    monkeypatch.setattr(runtime, "default_environment", lambda: {"sys_platform": "win32"})
    assert set(runtime.dependencies(["root"])) == {"root", "common"}
    assert set(runtime.dependencies(["root[engine]"])) == {"root", "common", "extra-lib"}
    with pytest.raises(RuntimeError, match="does not satisfy"):
        runtime.dependencies(["extra-lib>=3"])


@pytest.mark.parametrize(
    "name",
    [
        "app/ivistek_trainer.py",
        "runtime/site-packages/ivistek_runtime/execution.py",
        "app/code.pyc",
        "credentials.json",
        "web/app.js.map",
    ],
)
def test_bundle_rejects_first_party_source_and_credentials(bundle, tmp_path, name):
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"bad")
    with pytest.raises(RuntimeError):
        bundle.audit_bundle(tmp_path)


def test_bundle_allows_official_sources_and_exact_bootstrap(bundle, tmp_path):
    path = tmp_path / "runtime/site-packages/torch/__init__.py"
    path.parent.mkdir(parents=True)
    path.write_text("# official framework")
    (tmp_path / "launch.py").write_text(bundle.BOOTSTRAP, encoding="utf-8")
    assert len(bundle.audit_bundle(tmp_path)) == 2
    (tmp_path / "launch.py").write_text("# altered bootstrap")
    with pytest.raises(RuntimeError, match="bootstrap"):
        bundle.audit_bundle(tmp_path)


def test_copy_dependency_excludes_machine_paths_and_cli_wrappers(bundle, tmp_path):
    runtime = importlib.import_module("bundle_runtime")
    source, target = tmp_path / "installed", tmp_path / "release"
    source.mkdir()
    (source / "library.py").write_text("pass")
    (source / "library.pth").write_text("private/development/path")
    (source / "direct_url.json").write_text("private/development/path")
    distribution = SimpleNamespace(
        name="library",
        files=[
            Path(name)
            for name in ("library.py", "library.pth", "direct_url.json", "../Scripts/tool.exe")
        ],
        locate_file=lambda item: source / item,
    )
    runtime.copy_dependency(distribution, target)
    assert [p.name for p in target.iterdir()] == ["library.py"]


def test_stale_editable_metadata_cannot_omit_new_engine_dependency(bundle, tmp_path):
    runtime = importlib.import_module("bundle_runtime")
    project = tmp_path / "pyproject.toml"
    project.write_text(
        '[project]\nname="example"\nversion="1.0"\ndependencies=["common>=1"]\n[project.optional-dependencies]\nengine=["onnx>=1"]\n'
    )
    stale = SimpleNamespace(name="example", version="1.0", requires=["common>=1"])
    with pytest.raises(RuntimeError, match="Stale installed metadata"):
        runtime.validate_project_metadata(project, stale)
    stale.requires.append('onnx>=1; extra == "engine"')
    runtime.validate_project_metadata(project, stale)


def test_archive_verifies_bundle_and_rejects_changed_files(bundle, tmp_path):
    archive = importlib.import_module("archive_bundle")
    directory = tmp_path / "server"
    (directory / "app").mkdir(parents=True)
    binary = directory / "app/ivistek_example.pyd"
    binary.write_bytes(b"compiled-example")
    manifest = {
        "format": 2,
        "side": "server",
        "version": "test",
        "files": bundle.audit_bundle(directory),
    }
    (directory / "release.json").write_text(json.dumps(manifest))
    binary.write_bytes(b"changed")
    with pytest.raises(ValueError, match="manifest"):
        archive.archive(directory)
    assert not list(tmp_path.glob("*.zip*"))
    binary.write_bytes(b"compiled-example")
    result = archive.archive(directory)
    assert result.exists() and result.with_suffix(".zip.sha256").is_file()
    with pytest.raises(FileExistsError):
        archive.archive(directory)
    previous = result.read_bytes()
    binary.write_bytes(b"changed-again")
    with pytest.raises(ValueError, match="manifest"):
        archive.archive(directory, replace=True)
    assert result.read_bytes() == previous
    manifest["files"] = bundle.audit_bundle(directory)
    (directory / "release.json").write_text(json.dumps(manifest))
    assert archive.archive(directory, replace=True) == result


def test_training_font_uses_local_asset_without_overwriting_existing(tmp_path):
    from ivistek_trainer.worker import prepare_local_font

    fonts, config = tmp_path / "fonts", tmp_path / "engine"
    fonts.mkdir()
    prepare_local_font(config, fonts)
    assert not config.exists()
    (fonts / "arial.ttf").write_bytes(b"local-font")
    prepare_local_font(config, fonts)
    target = config / "Ultralytics/Arial.ttf"
    assert target.read_bytes() == b"local-font"
    (fonts / "arial.ttf").write_bytes(b"different")
    prepare_local_font(config, fonts)
    assert target.read_bytes() == b"local-font" and not list(config.rglob("*.tmp"))
