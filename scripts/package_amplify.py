"""Package the Vite build for an Amplify manual deployment."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
import argparse
import re


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=root / "web" / "dist")
    parser.add_argument(
        "--output", type=Path, default=root / "web" / "health-watch-web-amplify-v6.zip"
    )
    args = parser.parse_args()

    dist = args.dist.resolve()
    index = dist / "index.html"
    if not index.is_file():
        parser.error(f"Missing build output: {index}. Run 'npm run build' in web first.")

    html = index.read_text(encoding="utf-8")
    assets = re.findall(r'(?:src|href)="(/assets/[^"?#]+)', html)
    if not assets:
        parser.error("index.html does not reference any /assets/ files")
    for asset in assets:
        if not (dist / asset.lstrip("/")).is_file():
            parser.error(f"Missing asset referenced by index.html: {asset}")

    files = sorted(path for path in dist.rglob("*") if path.is_file())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(args.output, "w", ZIP_DEFLATED, compresslevel=9) as archive:
        for path in files:
            archive.write(path, path.relative_to(dist).as_posix())

    with ZipFile(args.output) as archive:
        names = set(archive.namelist())
        for asset in assets:
            if asset.lstrip("/") not in names:
                raise RuntimeError(f"Asset not found in ZIP: {asset}")
        if any("\\" in name for name in names):
            raise RuntimeError("ZIP contains a Windows-style path")
    print(f"Created {args.output} with {len(files)} files")


if __name__ == "__main__":
    main()
