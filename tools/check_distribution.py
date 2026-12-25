"""Build a distribution and exercise the installed CLI outside the checkout."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def main() -> None:
    project = Path(__file__).resolve().parents[1]
    with TemporaryDirectory(prefix="oss-contributor-") as tmp:
        work = Path(tmp)
        dist = work / "dist"
        runtime_lock = work / "requirements.txt"
        venv = work / "venv"
        binaries = venv / ("Scripts" if os.name == "nt" else "bin")
        python = binaries / ("python.exe" if os.name == "nt" else "python")
        oss = binaries / ("oss.exe" if os.name == "nt" else "oss")
        subprocess.run(["uv", "build", "--no-sources", "--out-dir", dist], cwd=project, check=True)
        wheels = list(dist.glob("*.whl"))
        if len(wheels) != 1 or len(list(dist.glob("*.tar.gz"))) != 1:
            raise RuntimeError("Expected exactly one wheel and one source distribution.")
        subprocess.run(
            [
                "uv",
                "export",
                "--locked",
                "--no-dev",
                "--no-emit-project",
                "--format",
                "requirements-txt",
                "--output-file",
                runtime_lock,
                "--quiet",
            ],
            cwd=project,
            check=True,
        )
        subprocess.run(["uv", "venv", "--python", sys.executable, venv], cwd=work, check=True)
        subprocess.run(
            ["uv", "pip", "sync", "--python", python, "--require-hashes", runtime_lock],
            cwd=work,
            check=True,
        )
        subprocess.run(
            ["uv", "pip", "install", "--python", python, "--no-deps", wheels[0]],
            cwd=work,
            check=True,
        )
        subprocess.run(["uv", "pip", "check", "--python", python], cwd=work, check=True)
        env = os.environ.copy()
        for name in ("PYTHONPATH", "GITHUB_TOKEN", "GH_TOKEN"):
            env.pop(name, None)
        subprocess.run([oss, "--help"], cwd=work, env=env, check=True)
        # `uvx oss-contributor` needs a command with the package's own name.
        subprocess.run(
            ["uvx", "--python", sys.executable, "--from", wheels[0], "oss-contributor", "--help"],
            cwd=work,
            env=env,
            stdout=subprocess.DEVNULL,
            check=True,
        )
        result = subprocess.run(
            [oss, "--db", work / "smoke.db", "status"],
            cwd=work,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        if "0 issues in 0 repositories" not in result.stdout:
            raise RuntimeError("The installed CLI could not open its empty database.")
        subprocess.run(
            [python, project / "examples/offline_demo.py"], cwd=work, env=env, check=True
        )
        print("Built wheel and sdist; uvx, installed CLI help, status and offline demo passed.")


if __name__ == "__main__":
    main()
