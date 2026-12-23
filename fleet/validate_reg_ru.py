"""Проверяет site.zip и подготавливает локальный артефакт для REG.RU."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import stat
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile


ROOT_FILES = {
    "index.html", "404.html", "privacy.html", "requisites.html",
    "robots.txt", "sitemap.xml", "favicon.png",
}
PAGES_FILES = {"CNAME", ".nojekyll"}
ASSET_TYPES = {".css", ".js", ".svg", ".jpg", ".jpeg", ".png", ".webp", ".ico", ".woff", ".woff2"}
COMPONENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
VEHICLE_PAGE = re.compile(r"cars/[a-z0-9-]+/index\.html")
MAX_ARCHIVE_BYTES = 64 * 1024**2
MAX_EXPANDED_BYTES = 256 * 1024**2
MAX_ENTRIES = 4096


def verify_entries(entries, required):
    if len(entries) > MAX_ENTRIES or sum(entry.file_size for entry in entries) > MAX_EXPANDED_BYTES:
        raise ValueError("Архив превышает лимит распаковки")

    files = set()
    seen = set()
    for entry in entries:
        name = entry.filename.removesuffix("/") if entry.is_dir() else entry.filename
        if entry.orig_filename != entry.filename or (
            name not in PAGES_FILES and not all(COMPONENT.fullmatch(part) for part in name.split("/"))
        ):
            raise ValueError(f"Недопустимый путь ZIP: {entry.orig_filename!r}")
        if name.casefold() in seen:
            raise ValueError(f"Повтор пути ZIP: {name!r}")
        seen.add(name.casefold())
        kind = stat.S_IFMT(entry.external_attr >> 16)
        expected = stat.S_IFDIR if entry.is_dir() else stat.S_IFREG
        if kind not in (0, expected) or entry.flag_bits & 1:
            raise ValueError(f"Недопустимый тип записи ZIP: {name!r}")

        if entry.is_dir():
            if entry.file_size or not (name in {"assets", "cars"} or name.startswith(("assets/", "cars/"))):
                raise ValueError(f"Недопустимый каталог ZIP: {name!r}")
            continue
        if not (name in ROOT_FILES | PAGES_FILES or VEHICLE_PAGE.fullmatch(name) or
                (name.startswith("assets/") and Path(name).suffix in ASSET_TYPES)):
            raise ValueError(f"Недопустимый файл сайта: {name!r}")
        if name in required and name != ".nojekyll" and not entry.file_size:
            raise ValueError(f"Пустой обязательный файл: {name!r}")
        files.add(name)

    missing = required - files
    if missing:
        raise ValueError(f"Отсутствуют обязательные файлы: {', '.join(sorted(missing))}")
    files_lower = {name.casefold() for name in files}
    for entry in entries:
        if any(parent.as_posix().casefold() in files_lower
               for parent in Path(entry.filename).parents):
            raise ValueError(f"Файл используется как каталог: {entry.filename!r}")


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024**2), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def prepare(archive_path, destination, required):
    if destination.exists() or destination.is_symlink():
        raise ValueError("Каталог результата должен отсутствовать")
    if archive_path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError("ZIP превышает допустимый размер")

    with TemporaryDirectory(dir=destination.parent) as temporary:
        package = Path(temporary) / "package"
        site = package / "public"
        site.mkdir(parents=True)
        with ZipFile(archive_path) as archive:
            entries = archive.infolist()
            verify_entries(entries, required)
            for entry in entries:
                if entry.is_dir() or entry.filename in PAGES_FILES:
                    archive.read(entry)
                    continue
                target = site / entry.filename
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, target.open("xb") as file:
                    shutil.copyfileobj(source, file)

        with (package / "SHA256SUMS").open("w", encoding="ascii") as manifest:
            for file in sorted(site.rglob("*")):
                if file.is_file():
                    manifest.write(f"{digest(file)}  {file.relative_to(site).as_posix()}\n")
        package.rename(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    data = json.loads((Path(__file__).resolve().parents[1] / "fleet.json").read_text(encoding="utf-8"))
    required = ROOT_FILES | PAGES_FILES | {data["home_social_image"]["src"]}
    required.update(vehicle["path"].lstrip("/") + "index.html" for vehicle in data["vehicles"])
    try:
        prepare(args.archive, args.destination, required)
    except (BadZipFile, OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"Проверка ZIP не пройдена: {error}\n")


if __name__ == "__main__":
    main()
