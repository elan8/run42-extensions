"""Package a tested LabWired host and the matching license notices."""

import argparse
import shutil
import tarfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def package(platform: str, host: Path, output: Path) -> None:
    windows = platform == "windows-x64"
    suffix = ".exe" if windows else ""
    output.mkdir(parents=True, exist_ok=True)
    shutil.copy2(host, output / f"run42-elf-host-{platform}{suffix}")
    files = {
        f"run42-elf-host{suffix}": host,
        "LICENSE": ROOT / "LICENSE",
        "LICENSE-LabWired": ROOT / ".cache/labwired/LICENSE",
        "upstream.json": HERE / "upstream.json",
    }
    if windows:
        with ZipFile(output / f"run42-labwired-{platform}.zip", "w", ZIP_DEFLATED) as archive:
            for name, path in files.items():
                archive.write(path, name)
    else:
        with tarfile.open(output / f"run42-labwired-{platform}.tar.gz", "w:gz") as archive:
            for name, path in files.items():
                archive.add(path, arcname=name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform", choices=("linux-x64", "windows-x64"))
    parser.add_argument("host", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    package(args.platform, args.host, args.output)
