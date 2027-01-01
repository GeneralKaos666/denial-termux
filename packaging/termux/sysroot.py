#!/usr/bin/env python3
"""Populate a Termux aarch64 sysroot from packaging/termux/sysroot.toml.

The extractor resolves Termux apt packages from the configured repositories,
downloads and verifies them, extracts them with `dpkg-deb -x`, and writes the
same sysroot layout as flutter-for-termux: the Termux root at
data/data/com.termux/files/usr with a top-level `usr` symlink to it.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.parse
import urllib.request

ARCH = "aarch64"
USER_AGENT = "denial-termux-sysroot/1"
DOWNLOAD_WORKERS = 8
DOWNLOAD_ATTEMPTS = 3


def log(message: str) -> None:
    print(f"denial-termux sysroot: {message}", file=sys.stderr)


def _normalize_repo(repo: str) -> str:
    parsed = urllib.parse.urlparse(str(repo))
    if not parsed.scheme:
        path = pathlib.Path(str(repo)).expanduser().resolve()
        return path.as_uri().rstrip("/") + "/"
    return str(repo).rstrip("/") + "/"


def _open_url(url: str, timeout: float = 120.0):
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme == "file":
        return open(urllib.request.url2pathname(parsed.path), "rb")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(request, timeout=timeout)


def _fetch_bytes(url: str) -> bytes:
    with _open_url(url) as response:
        return response.read()


def _parse_packages(text: str) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    last_key: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r")
        if not line:
            if current is not None:
                entries.append(current)
            current = None
            last_key = None
            continue
        if line[0] in " \t":
            if current is not None and last_key is not None:
                current[last_key] += "\n" + line.strip()
            continue
        if ":" not in line:
            last_key = None
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        if key == "Package":
            if current is not None:
                entries.append(current)
            current = {"Package": value}
        elif current is not None:
            current[key] = value
        last_key = key
    if current is not None:
        entries.append(current)
    return entries


def _load_sources(config: dict) -> list[dict]:
    sysroot = config.get("sysroot", config)
    sources = []
    for name, section in sysroot.items():
        if not isinstance(section, dict):
            continue
        repo = section.get("repo")
        dist = section.get("dist")
        pkgs = section.get("pkgs", [])
        if not repo or not dist or not pkgs:
            raise ValueError(f'bad sysroot source: "{name}"')
        sources.append(
            {
                "name": name,
                "repo": _normalize_repo(repo),
                "dist": dist,
                "pkgs": list(pkgs),
            }
        )
    if not sources:
        raise ValueError("sysroot.toml has no package sources")
    return sources


def _load_indexes(sources: list[dict], arch: str) -> tuple[dict, dict, list[dict]]:
    by_source: dict[str, dict[str, dict]] = {}
    global_index: dict[str, dict] = {}
    provides: dict[str, dict] = {}
    for source in sources:
        url = urllib.parse.urljoin(
            source["repo"], f"dists/{source['dist']}/main/binary-{arch}/Packages"
        )
        log(f"reading {url}")
        entries = _parse_packages(_fetch_bytes(url).decode("utf-8", "replace"))
        source_index: dict[str, dict] = {}
        for raw in entries:
            name = raw.get("Package")
            filename = raw.get("Filename")
            if not name or not filename:
                continue
            meta = {
                "name": name,
                "version": raw.get("Version", ""),
                "url": urllib.parse.urljoin(source["repo"], filename),
                "archive_path": filename,
                "size": int(raw.get("Size", 0) or 0),
                "sha256": raw.get("SHA256", ""),
                "repo": source["repo"],
                "dist": source["dist"],
                "depends": " ".join(
                    part
                    for part in (
                        raw.get("Pre-Depends"),
                        raw.get("Depends"),
                    )
                    if part
                ),
            }
            source_index[name] = meta
            global_index.setdefault(name, meta)
            for virtual in raw.get("Provides", "").split(","):
                provided = virtual.split("(", 1)[0].strip()
                if provided:
                    provides.setdefault(provided, []).append(meta)
        by_source[source["name"]] = source_index
    resolved_sources = [
        (source, by_source[source["name"]]) for source in sources
    ]
    return global_index, provides, resolved_sources


def _dependency_alternatives(value: str):
    for clause in value.split(","):
        alternatives = []
        for alt in clause.split("|"):
            name = alt.split("(", 1)[0].split("[", 1)[0].strip()
            if ":" in name:
                name = name.split(":", 1)[0].strip()
            if name:
                alternatives.append(name)
        if alternatives:
            yield alternatives


def _resolve(
    source_indexes: list[tuple[dict, dict[str, dict]]],
    global_index: dict[str, dict],
    provides: dict[str, list[dict]],
) -> dict[str, dict]:
    selected: dict[str, dict] = {}
    stack: list[dict] = []

    for source, source_index in source_indexes:
        for name in source["pkgs"]:
            meta = source_index.get(name) or global_index.get(name)
            if meta is None:
                raise FileNotFoundError(f"package not found: {name}")
            stack.append(meta)

    while stack:
        meta = stack.pop()
        name = meta["name"]
        if name in selected:
            continue
        selected[name] = meta
        for alternatives in _dependency_alternatives(meta["depends"]):
            for alt in alternatives:
                dep = global_index.get(alt)
                if dep is not None:
                    if dep["name"] not in selected:
                        stack.append(dep)
                    break
                providers = provides.get(alt, [])
                if providers:
                    dep = providers[0]
                    if dep["name"] not in selected:
                        stack.append(dep)
                    break
    return selected


def _download(meta: dict, directory: pathlib.Path) -> tuple[str, str, int]:
    basename = pathlib.Path(meta["archive_path"]).name
    destination = directory / f"{meta['name']}_{basename}"
    last_error: Exception | None = None
    for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
        digest = hashlib.sha256()
        size = 0
        try:
            with _open_url(meta["url"]) as response, open(destination, "wb") as handle:
                while True:
                    chunk = response.read(1 << 16)
                    if not chunk:
                        break
                    digest.update(chunk)
                    size += len(chunk)
                    handle.write(chunk)
            actual = digest.hexdigest()
            expected = meta.get("sha256", "")
            if expected and actual != expected:
                raise ValueError(
                    f"sha256 mismatch for {meta['name']}: expected {expected}, got {actual}"
                )
            return str(destination), actual, size
        except Exception as error:  # noqa: BLE001 - retried and reported below
            last_error = error
            if attempt < DOWNLOAD_ATTEMPTS:
                time.sleep(attempt)
    raise RuntimeError(f"download failed: {meta['name']}: {last_error}")


def _extract(out: pathlib.Path, deb: pathlib.Path) -> None:
    subprocess.run(["dpkg-deb", "-x", str(deb), str(out)], check=True)


def _prepare_out(out: pathlib.Path) -> None:
    if len(out.parts) <= 1:
        raise ValueError(f'refusing to wipe sysroot output path: "{out}"')
    if not out.exists():
        out.mkdir(parents=True)
        return
    if not out.is_dir():
        raise ValueError(f'sysroot output is not a directory: "{out}"')
    for child in out.iterdir():
        if child.is_symlink() or child.is_file():
            child.unlink()
        else:
            shutil.rmtree(child)


def _tree_hash(out: pathlib.Path, exclude: pathlib.Path | None = None) -> str:
    excluded = exclude.resolve() if exclude is not None else None
    digest = hashlib.sha256()
    for path in sorted(out.rglob("*")):
        if excluded is not None and path.resolve() == excluded:
            continue
        if path.is_symlink():
            digest.update(f"L:{path.relative_to(out)}:{os.readlink(path)}\n".encode())
        elif path.is_file():
            digest.update(f"F:{path.relative_to(out)}:".encode())
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _write_lock(lock_path: pathlib.Path, arch: str, selected: dict[str, dict], tree_hash: str) -> None:
    packages = {}
    for name in sorted(selected):
        meta = selected[name]
        packages[name] = {
            "name": name,
            "version": meta.get("version", ""),
            "url": meta.get("url", ""),
            "sha256": meta.get("sha256", ""),
            "size": meta.get("size", 0),
            "archive_path": meta.get("archive_path", ""),
            "repo": meta.get("repo", ""),
            "dist": meta.get("dist", ""),
        }
    entry = {
        "arch": "arm64" if arch == "aarch64" else arch,
        "created_at": datetime.datetime.now(datetime.UTC).isoformat(),
        "tree_hash": tree_hash,
        "packages": packages,
    }
    data = {arch: entry}
    if arch == "aarch64":
        data["arm64"] = entry
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text(
        json.dumps(data, separators=(",", ":"), sort_keys=True) + "\n",
        encoding="utf-8",
    )
    log(f"wrote sysroot lock: {lock_path} ({len(packages)} packages)")


def populate(toml_path: pathlib.Path, out: pathlib.Path, arch: str, lock_path: pathlib.Path) -> None:
    if arch == "arm64":
        arch = "aarch64"
    if arch != "aarch64":
        raise ValueError(f"unsupported termux architecture: {arch}")
    if shutil.which("dpkg-deb") is None:
        raise RuntimeError("missing required command: dpkg-deb")

    with open(toml_path, "rb") as handle:
        config = tomllib.load(handle)
    sources = _load_sources(config)
    global_index, provides, source_indexes = _load_indexes(sources, arch)
    selected = _resolve(source_indexes, global_index, provides)
    log(f"resolved {len(selected)} packages")

    _prepare_out(out)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = pathlib.Path(tmp)
        downloads: dict[str, pathlib.Path] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS) as pool:
            futures = {
                pool.submit(_download, meta, tmp_path): name
                for name, meta in selected.items()
            }
            for future in concurrent.futures.as_completed(futures):
                name = futures[future]
                path, digest, size = future.result()
                selected[name]["sha256"] = digest
                if not selected[name].get("size"):
                    selected[name]["size"] = size
                downloads[name] = pathlib.Path(path)
        for name in sorted(downloads):
            _extract(out, downloads[name])
            log(f"extracted {name}")

    payload = out / "data" / "data" / "com.termux" / "files" / "usr"
    if not payload.is_dir():
        raise ValueError(f'sysroot payload missing: "{payload}"')

    usr = out / "usr"
    dst = "data/data/com.termux/files/usr"
    if usr.is_symlink():
        if os.readlink(usr) != dst and not usr.samefile(payload):
            raise ValueError(f'sysroot usr symlink points elsewhere: "{usr}"')
    elif usr.exists():
        if not usr.samefile(payload):
            raise ValueError(f'sysroot usr path is not the Termux payload: "{usr}"')
    else:
        usr.symlink_to(dst)

    lib_dir = payload / "lib"
    if lib_dir.is_dir():
        (lib_dir / "libpthread.a").write_bytes(b"INPUT(-lc)")

    _write_lock(lock_path, arch, selected, _tree_hash(out, exclude=lock_path))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    default_toml = pathlib.Path(__file__).resolve().with_name("sysroot.toml")
    parser.add_argument("--toml", type=pathlib.Path, default=default_toml)
    parser.add_argument("--out", type=pathlib.Path, required=True)
    parser.add_argument("--arch", default=ARCH)
    parser.add_argument("--lock", type=pathlib.Path, default=None)
    args = parser.parse_args(argv)
    out = args.out.resolve()
    lock_path = args.lock.resolve() if args.lock is not None else out / "sysroot.lock.json"
    try:
        populate(args.toml.resolve(), out, args.arch, lock_path)
    except Exception as error:  # noqa: BLE001 - CLI boundary
        log(f"error: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
