import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path


class PackagingTests(unittest.TestCase):
    def test_source_archive_build_includes_runtime_assets(self):
        root = Path(__file__).resolve().parents[1]
        package = root / "src" / "QuiltiX"
        assets = [
            package / "style.qss",
            package / "hotkeys" / "hotkeys.json",
            *(path for path in (package / "resources").rglob("*") if path.is_file()),
        ]
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "source"
            shutil.copytree(
                package,
                source / "src" / "QuiltiX",
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
            for name in ("pyproject.toml", "README.md", "LICENSE"):
                shutil.copy2(root / name, source / name)
            wheels = Path(temp) / "wheels"
            result = subprocess.run(
                [sys.executable, "-m", "pip", "wheel", str(source), "--no-deps", "--wheel-dir", str(wheels)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            with zipfile.ZipFile(next(wheels.glob("*.whl"))) as wheel:
                missing = [
                    asset.relative_to(package.parent).as_posix()
                    for asset in assets
                    if asset.relative_to(package.parent).as_posix() not in wheel.namelist()
                ]
            self.assertFalse(missing, f"Runtime assets missing from wheel: {missing}")
