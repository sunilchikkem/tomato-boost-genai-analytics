from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from src.analytics.build_warehouse import (
    CSV_COLUMNS,
    DEFAULT_OUTPUT_PATH,
    build_warehouse,
)


DEFAULT_DATASET_URL = (
    "https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832535136-tomato_ads_v1.zip"
)
MAX_ARCHIVE_BYTES = 500 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024
_BUILD_LOCK = threading.Lock()


class WarehouseBootstrapError(RuntimeError):
    """Raised when the hosted app cannot obtain or build its warehouse."""


def ensure_warehouse(output_path: Path) -> Path:
    output_path = output_path.resolve()
    if output_path.is_file():
        return output_path

    with _BUILD_LOCK:
        if output_path.is_file():
            return output_path

        dataset_url = os.getenv("BOOST_DATASET_URL", DEFAULT_DATASET_URL)
        try:
            with tempfile.TemporaryDirectory(prefix="boost-warehouse-") as temp_dir:
                temp_path = Path(temp_dir)
                archive_path = temp_path / "dataset.zip"
                request = urllib.request.Request(
                    dataset_url,
                    headers={"User-Agent": "Tomato-Boost-Analytics/1.0"},
                )
                downloaded_bytes = 0
                with urllib.request.urlopen(request, timeout=60) as response:
                    with archive_path.open("wb") as archive_file:
                        while chunk := response.read(1024 * 1024):
                            downloaded_bytes += len(chunk)
                            if downloaded_bytes > MAX_ARCHIVE_BYTES:
                                raise WarehouseBootstrapError(
                                    "The source dataset archive exceeds the "
                                    "500 MiB download limit."
                                )
                            archive_file.write(chunk)

                raw_dir = temp_path / "raw"
                raw_dir.mkdir()
                required_files = set(CSV_COLUMNS)
                extracted_files: dict[str, zipfile.ZipInfo] = {}
                with zipfile.ZipFile(archive_path) as archive:
                    total_uncompressed = sum(info.file_size for info in archive.infolist())
                    if total_uncompressed > MAX_UNCOMPRESSED_BYTES:
                        raise WarehouseBootstrapError(
                            "The source dataset archive exceeds the 1 GiB "
                            "uncompressed limit."
                        )
                    for info in archive.infolist():
                        filename = Path(info.filename.replace("\\", "/")).name
                        if filename in required_files and not info.is_dir():
                            if filename in extracted_files:
                                raise WarehouseBootstrapError(
                                    f"The dataset archive contains duplicate "
                                    f"{filename} files."
                                )
                            extracted_files[filename] = info

                    missing_files = required_files - extracted_files.keys()
                    if missing_files:
                        missing = ", ".join(sorted(missing_files))
                        raise WarehouseBootstrapError(
                            f"The source dataset is missing required CSV files: {missing}."
                        )

                    for filename, info in extracted_files.items():
                        with archive.open(info) as source, (raw_dir / filename).open(
                            "wb"
                        ) as destination:
                            shutil.copyfileobj(source, destination)

                build_warehouse(raw_dir=raw_dir, output_path=output_path)
        except WarehouseBootstrapError:
            raise
        except (
            OSError,
            ValueError,
            sqlite3.Error,
            TimeoutError,
            urllib.error.URLError,
            zipfile.BadZipFile,
        ) as error:
            raise WarehouseBootstrapError(
                "Could not download or unpack the source dataset. Check network "
                "access and BOOST_DATASET_URL."
            ) from error

    if not output_path.is_file():
        raise WarehouseBootstrapError(
            f"Warehouse build finished without creating {output_path}."
        )
    return output_path


def main() -> None:
    output_path = Path(
        os.getenv("BOOST_DATABASE_PATH", str(DEFAULT_OUTPUT_PATH))
    )
    print(f"Preparing analytics warehouse at {output_path}", flush=True)
    ensure_warehouse(output_path)
    print("Analytics warehouse is ready.", flush=True)


if __name__ == "__main__":
    main()
