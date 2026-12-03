"""Build the portable Windows x64 release from the Python Software Foundation's NuGet runtime."""

import argparse
from base64 import b64encode
from hashlib import sha512
from io import BytesIO
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parent
VERSION = "3.14.10"
URL = f"https://api.nuget.org/v3-flatcontainer/python/{VERSION}/python.{VERSION}.nupkg"
# The SHA-512 published in the NuGet catalog entry for this version.
PACKAGE_HASH = "fZln2RPYmfZLoVEYVNaczQCatkuZyLHSuhhMhjzmgtHSFP+mlChqyVpVmjr5Wi2o6ZQ3WwK+B0vefqz9kCpTcQ=="
GAME_FILES = ("holdem.py", "engine.py", "bots.py", "tournament.py", "storage.py", "启动游戏.bat")
FOLDER = "Texas-Holdem/"


def build(output, package):
    if package:
        data = package.read_bytes()
    else:
        with urlopen(URL, timeout=60) as response:
            data = response.read()
    if b64encode(sha512(data).digest()).decode("ascii") != PACKAGE_HASH:
        raise ValueError("The Python runtime failed SHA-512 verification.")

    with ZipFile(BytesIO(data)) as runtime, ZipFile(output, "w", ZIP_DEFLATED) as release:
        for filename in GAME_FILES:
            release.write(ROOT / filename, FOLDER + filename)
        if (ROOT / "README.md").is_file():
            release.write(ROOT / "README.md", FOLDER + "README.md")
        for member in runtime.infolist():
            if not member.filename.startswith("tools/") or member.is_dir():
                continue
            filename = member.filename.removeprefix("tools/")
            if filename.startswith(("include/", "libs/", "Scripts/", "Lib/site-packages/")):
                continue
            release.writestr(FOLDER + "runtime/" + filename, runtime.read(member))
        release.writestr(FOLDER + "runtime/python314._pth", b".\r\nDLLs\r\nLib\r\n..\r\n")

    with ZipFile(output) as release:
        damaged = release.testzip()
        if damaged:
            raise ValueError(f"ZIP verification failed for {damaged}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Destination ZIP file")
    parser.add_argument("--runtime-package", type=Path, help="Use an already downloaded NuGet package")
    args = parser.parse_args()
    build(args.output, args.runtime_package)
