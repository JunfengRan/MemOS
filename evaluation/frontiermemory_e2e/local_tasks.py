"""Make local copies of FrontierMemory tasks whose images already contain tmux.

Terminus-2 drives a tmux session and installs tmux during agent setup when the image lacks
it. Harbor applies the task's network baseline in that phase, and the DeepSWE tasks have
none, so the install fails. Each copy keeps the instruction, tests and solution untouched
and only adds tmux to the agent image:

- prebuilt `docker_image`: build `FROM <image>` plus tmux locally and point the copy at it;
- Dockerfile build: append the tmux install to the copy's Dockerfile.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import tempfile

from pathlib import Path


INSTALL = (
    "RUN (command -v tmux >/dev/null) || (apt-get update && "
    "DEBIAN_FRONTEND=noninteractive apt-get install -y tmux && rm -rf /var/lib/apt/lists/*)"
)
_IMAGE = re.compile(r'^docker_image\s*=\s*"([^"]+)"', re.MULTILINE)


def local_tag(task: str) -> str:
    return f"frontier-e2e-tmux/{task}:1"


def prepare(source: Path, target: Path, *, build: bool = True) -> str:
    """Copy one task and give its agent image tmux; return how the image was changed."""
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target)
    config = target / "task.toml"
    text = config.read_text()
    match = _IMAGE.search(text)
    if match:
        image = match.group(1)
        tag = local_tag(source.name)
        if build:
            with tempfile.TemporaryDirectory() as context:
                (Path(context) / "Dockerfile").write_text(f"FROM {image}\n{INSTALL}\n")
                subprocess.run(
                    ["docker", "build", "--platform", "linux/amd64", "-t", tag, context],
                    check=True,
                )
        config.write_text(text.replace(match.group(0), f'docker_image = "{tag}"', 1))
        return f"prebuilt image {image} -> {tag}"
    dockerfile = target / "environment" / "Dockerfile"
    if "tmux" in dockerfile.read_text():
        return "Dockerfile already installs tmux"
    dockerfile.write_text(dockerfile.read_text().rstrip() + f"\n\n{INSTALL}\n")
    return "Dockerfile + tmux"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Downloaded dataset folder")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("tasks", nargs="+")
    args = parser.parse_args()
    for task in args.tasks:
        print(f"{task}: {prepare(args.source / task, args.out / task)}", flush=True)


if __name__ == "__main__":
    main()
