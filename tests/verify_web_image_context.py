"""Generate and build web in the subset admitted by its Dockerfile ignore file."""

import argparse
import re
import shutil
import subprocess
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = ROOT / "infra/web/Dockerfile"


def retained(name: str, rules: list[str]) -> bool:
    path = PurePosixPath(name)
    candidates = [name, *(str(parent) for parent in path.parents if parent != PurePosixPath("."))]
    included = True
    for raw in rules:
        rule = raw.strip()
        if not rule or rule.startswith("#"):
            continue
        allow = rule.startswith("!")
        pattern = rule.removeprefix("!").strip("/")
        # This allowlist uses root-relative names and globs with terminal '*' or '**'.
        if not re.fullmatch(r"[\w./-]*\*{0,2}", pattern):
            raise ValueError(f"Unsupported pattern in Web context verification: {pattern}")
        if any(fnmatchcase(candidate, pattern) for candidate in candidates):
            included = allow
    return included


def verify(output: Path, dependencies: Path) -> None:
    rules = DOCKERFILE.with_name("Dockerfile.dockerignore").read_text().splitlines()
    for excluded in ("web/.env.local", "web/node_modules/a/file", "web/dist/index.html", ".data/original"):
        if retained(excluded, rules):
            raise ValueError(f"Disallowed Web build input admitted: {excluded}")
    names = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name in filter(None, names):
        if retained(name, rules):
            target = output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, target)
    # Inject the already installed local dependencies only after staging the context.
    (output / "web/node_modules").symlink_to(dependencies.resolve(), target_is_directory=True)
    for command in (("npm", "run", "contracts"), ("npm", "run", "build")):
        subprocess.run(command, cwd=output / "web", check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("dependencies", type=Path)
    args = parser.parse_args()
    verify(args.output, args.dependencies)
