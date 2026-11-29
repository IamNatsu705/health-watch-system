"""Package the standalone telemetry Lambda for an AWS console upload."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    source = root / "infra" / "cloud" / "lambda_function.py"
    output = root / ".tmp" / "health-watch-telemetry-lambda.zip"
    output.parent.mkdir(parents=True, exist_ok=True)

    with ZipFile(output, "w", ZIP_DEFLATED, compresslevel=9) as archive:
        archive.write(source, "lambda_function.py")

    with ZipFile(output) as archive:
        names = archive.namelist()
        if names != ["lambda_function.py"]:
            raise RuntimeError(f"Unexpected Lambda archive contents: {names}")

    print(f"Created {output} ({output.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
