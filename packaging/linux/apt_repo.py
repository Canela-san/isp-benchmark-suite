"""The ISP Bench APT repository: the ``.deb`` of the latest releases, signed, laid out for apt.

    python3 packaging/linux/apt_repo.py DEB_FOLDER OUTDIR [--key FINGERPRINT] [--test-key]

writes in OUTDIR:

- ``pool/main/i/ispbench/*.deb`` and ``dists/stable/main/binary-amd64/Packages`` (``.gz``, ``.xz``);
- ``dists/stable/Release``, signed as ``InRelease`` and ``Release.gpg`` with the GnuPG key
  (``--key``, or the only secret key of ``GNUPGHOME``);
- ``ispbench.gpg`` (public key, in the format ``Signed-By`` reads) and ``ispbench.sources``: the
  same files the package installs (``deb.py``), so downloading them first creates no conflict;
- ``index.html``: how to install.

``.github/workflows/apt.yml`` runs it for every published release and publishes OUTDIR on GitHub
Pages (``deb.REPO_URL``). Needs only ``apt-ftparchive`` (package apt-utils) and ``gpg``.
"""

from __future__ import annotations

import argparse
import gzip
import html
import lzma
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import deb

SUITE = "stable"
COMPONENT = "main"


def _run(*argv: str, **options: object) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(argv, check=True, capture_output=True, **options)  # type: ignore[call-overload]


def install_commands() -> list[str]:
    """The install commands (README, documentation and the repository page)."""
    return [
        f"sudo wget -qO {deb.KEYRING_FILE} {deb.REPO_URL}/ispbench.gpg",
        f"sudo wget -qO {deb.SOURCES_FILE} {deb.REPO_URL}/ispbench.sources",
        "sudo apt update",
        f"sudo apt install {deb.PACKAGE}",
    ]


def page() -> str:
    commands = "\n".join(html.escape(c) for c in install_commands())
    return f"""<!doctype html>
<html lang="pt-BR">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>ISP Bench: repositório apt</title>
<style>body{{font:16px/1.55 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;
color:#1c2330;background:#f5f7fa}}pre{{background:#fff;border:1px solid #dde2ea;padding:1rem;
overflow-x:auto;border-radius:8px}}a{{color:#1b5cf0}}
@media (prefers-color-scheme:dark){{body{{color:#e7eaf0;background:#14181f}}
pre{{background:#1d232c;border-color:#2e3642}}a{{color:#5b8cff}}}}</style>
</head>
<body>
<h1>ISP Bench no Debian, Ubuntu e Pop!_OS</h1>
<p>Para instalar (uma vez), num terminal:</p>
<pre>{commands}</pre>
<p>Depois, o ISP Bench fica no menu de aplicativos, e as versões novas chegam pelo atualizador do
sistema (ou por <code>sudo apt upgrade</code>).</p>
<p>No Windows, instale pela Microsoft Store. O código e a documentação estão em
<a href="{deb.PROJECT_URL}">{deb.PROJECT_URL}</a>.</p>
</body>
</html>
"""


def build(
    debs: list[Path], outdir: Path, key: str | None = None, *, test_key: bool = False
) -> Path:
    """The signed repository in ``outdir`` (emptied first); returns the ``InRelease`` path.
    ``test_key`` publishes the public key of the signing GnuPG key instead of the project's."""
    if not debs:
        raise SystemExit("no .deb for the repository")
    if outdir.exists():
        shutil.rmtree(outdir)
    pool = outdir / "pool" / COMPONENT / deb.PACKAGE[0] / deb.PACKAGE
    pool.mkdir(parents=True)
    for package in debs:
        shutil.copy2(package, pool / package.name)
    listing = outdir / "dists" / SUITE / COMPONENT / "binary-amd64"
    listing.mkdir(parents=True)
    packages = _run("apt-ftparchive", "packages", "pool", cwd=outdir).stdout
    (listing / "Packages").write_bytes(packages)
    (listing / "Packages.gz").write_bytes(gzip.compress(packages, 9, mtime=0))
    (listing / "Packages.xz").write_bytes(lzma.compress(packages))
    fields = (
        ("Origin", "ISP Bench"),
        ("Label", "ISP Bench"),
        ("Suite", SUITE),
        ("Codename", SUITE),
        ("Architectures", "amd64"),
        ("Components", COMPONENT),
        ("Description", "ISP Bench, medidor da qualidade da internet"),
    )
    options = [f"-oAPT::FTPArchive::Release::{name}={value}" for name, value in fields]
    dists = outdir / "dists" / SUITE
    release = _run("apt-ftparchive", *options, "release", ".", cwd=dists).stdout
    (dists / "Release").write_bytes(release)
    sign = ["gpg", "--batch", "--yes", "--pinentry-mode", "loopback", "--digest-algo", "SHA512"]
    if key:
        sign += ["--local-user", key]
    _run(*sign, "--clearsign", "-o", str(dists / "InRelease"), str(dists / "Release"))
    _run(
        *sign, "--detach-sign", "--armor", "-o", str(dists / "Release.gpg"), str(dists / "Release")
    )
    # The project's public key (the same as in the package), checked against the signature: a
    # swapped key in the CI secret never gets published.
    public = None if test_key else deb.keyring()
    public = public or _run("gpg", "--batch", "--export", *([key] if key else [])).stdout
    if not public:
        raise SystemExit("no public key in GnuPG")
    (outdir / "ispbench.gpg").write_bytes(public)
    _run("gpgv", "--keyring", str(outdir / "ispbench.gpg"), str(dists / "InRelease"))
    (outdir / "ispbench.sources").write_text(deb.apt_source(), encoding="utf-8")
    (outdir / "index.html").write_text(page(), encoding="utf-8")
    (outdir / ".nojekyll").write_text("")  # Pages serves the files as they are
    return dists / "InRelease"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Builds and signs the ISP Bench APT repository.")
    parser.add_argument("deb_folder", type=Path)
    parser.add_argument("outdir", type=Path)
    parser.add_argument("--key", help="fingerprint of the signing key (default: the GNUPGHOME one)")
    parser.add_argument(
        "--test-key",
        action="store_true",
        help="publish the signing key's public part instead of the project's (CI tests)",
    )
    args = parser.parse_args(argv)
    debs = sorted(args.deb_folder.glob(f"{deb.PACKAGE}_*.deb"))
    sys.stdout.write(f"{build(debs, args.outdir.resolve(), args.key, test_key=args.test_key)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
