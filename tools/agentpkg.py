#!/usr/bin/env python3
"""Baut, signiert und prüft Agent-Pakete (docs/UPDATE_SECURITY.md). Nur Standardbibliothek und openssl.

  agentpkg.py keygen [--dir ~/.schullinux-signing]      Signaturschlüssel erzeugen (privat nur lokal, nie ins Repository)
  agentpkg.py build  [--key DATEI] [--out agent-packages] Paket aus client/ bauen und signieren
  agentpkg.py check  [--out agent-packages]             Pakete prüfen: Signatur, Prüfsummen, Übereinstimmung mit client/
"""
import argparse, gzip, hashlib, importlib.machinery, importlib.util, io, json, os, re, subprocess, sys, tarfile, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRUST = ROOT / "deployment" / "trust"
loader = importlib.machinery.SourceFileLoader("schullinux_updater", str(ROOT / "client" / "schullinux-updater"))
spec = importlib.util.spec_from_loader("schullinux_updater", loader)
updater = importlib.util.module_from_spec(spec)
loader.exec_module(updater)


def source_of(name):
    return ROOT / "client" / ("units" if name in updater.UNITS else "") / name


def agent_version():
    match = re.search(rb'^VERSION, PROTOCOL = "([0-9.]+)"', (ROOT / "client" / "schullinux-agent").read_bytes(), re.M)
    return match.group(1).decode()


def server_range():
    current = (ROOT / "VERSION").read_text().strip()
    major, minor, _ = (int(x) for x in current.split("."))
    return f"{major}.{minor}.0", f"{major}.{minor + 99}.0"


def build_files(extra_trust=()):
    names = [n for n in updater.ORDER if source_of(n).is_file()]
    return names, extra_trust


def deterministic_tar(files):
    """gzip-Archiv mit festen Zeitstempeln und Besitzern: gleiche Eingabe, gleiche Bytes."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode, info.uid, info.gid, info.uname, info.gname = len(data), 0, 0o644, 0, 0, "root", "root"
            archive.addfile(info, io.BytesIO(data))
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0, compresslevel=9) as handle:
        handle.write(raw.getvalue())
    return out.getvalue()


def make_manifest(files, version, key_id, released, revoke=()):
    entries = [{"path": n, "sha256": hashlib.sha256(d).hexdigest(), "size": len(d), "mode": "%04o" % (updater.COMPONENTS.get(n) or updater.UNITS.get(n, (0, 0o644)))[1]}
               for n, d in sorted(files.items())]
    low, high = server_range()
    return {"format": 1, "product": updater.PRODUCT, "version": version, "released": released, "architectures": ["all"],
            "supported_os": [f"{k} >= {v[0]}.{v[1]:02d}" for k, v in sorted(updater.SUPPORTED.items())],
            "min_server": low, "max_server": high, "min_agent": "0.6.0", "requires": ["python3", "openssl", "systemd"],
            "files": entries, "total_sha256": updater.total_hash(entries), "key_id": key_id, "revoke_keys": list(revoke)}


def sign(key, data):
    with tempfile.TemporaryDirectory() as work:
        message = Path(work, "m")
        message.write_bytes(data)
        return subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key), str(message)], check=True, stdout=subprocess.PIPE).stdout


def cmd_keygen(args):
    directory = Path(args.dir).expanduser()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = directory / "update-signing.key"
    if key.exists():
        sys.exit(f"{key} existiert bereits und wird nicht überschrieben.")
    subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(key)], check=True)
    os.chmod(key, 0o600)
    public = subprocess.run(["openssl", "ec", "-in", str(key), "-pubout"], check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
    identifier = updater.key_id(public)
    TRUST.mkdir(parents=True, exist_ok=True)
    (TRUST / f"{identifier}.pub").write_bytes(public)
    print(f"Privater Schlüssel: {key} (sichern, niemals weitergeben)\nÖffentlicher Schlüssel: {TRUST / (identifier + '.pub')} (ins Repository)\nKennung: {identifier}")


def cmd_build(args):
    key = Path(args.key).expanduser()
    public = subprocess.run(["openssl", "ec", "-in", str(key), "-pubout"], check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
    identifier = updater.key_id(public)
    if not (TRUST / f"{identifier}.pub").is_file():
        sys.exit("Der öffentliche Schlüssel dieses Signaturschlüssels fehlt in deployment/trust/.")
    names, _ = build_files()
    files = {n: source_of(n).read_bytes() for n in names}
    for pub in sorted(TRUST.glob("*.pub")):  # alle vertrauten Schlüssel gehen mit, damit neue Clients dieselbe Vertrauensbasis haben
        files["trust-" + pub.name] = pub.read_bytes()
    version = agent_version()
    released = os.environ.get("SOURCE_DATE", "") or __import__("datetime").date.today().isoformat()
    manifest = json.dumps(make_manifest(files, version, identifier, released), indent=1, sort_keys=True).encode() + b"\n"
    out = Path(args.out) / version
    out.mkdir(parents=True, exist_ok=True)
    (out / "package.tar.gz").write_bytes(deterministic_tar(files))
    (out / "manifest.json").write_bytes(manifest)
    (out / "manifest.sig").write_bytes(sign(key, manifest))
    print(f"Paket {version} gebaut und signiert (Schlüssel {identifier}): {out}")


def package_dirs(out):
    return sorted(path for path in Path(out).glob("*.*.*") if path.is_dir())


def cmd_check(args):
    problems = 0
    for directory in package_dirs(args.out):
        try:
            manifest, identifier = updater.verify_package((directory / "manifest.json").read_bytes(), (directory / "manifest.sig").read_bytes(), [TRUST])
            with tempfile.TemporaryDirectory() as work:
                updater.read_members(directory / "package.tar.gz", manifest, work)
                if manifest["version"] == agent_version():
                    for entry in manifest["files"]:
                        if entry["path"].startswith("trust-"):
                            continue
                        if (Path(work) / entry["path"]).read_bytes() != source_of(entry["path"]).read_bytes():
                            raise updater.UpdateError("stale", f"{entry['path']} weicht von client/ ab: Paket neu bauen")
            print(f"OK  {directory.name} (Schlüssel {identifier})")
        except (updater.UpdateError, OSError) as error:
            problems += 1
            print(f"FEHLER {directory.name}: {error}")
    if not package_dirs(args.out):
        print("Kein Paket vorhanden")
        problems += 1
    return 1 if problems else 0


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen")
    k.add_argument("--dir", default="~/.schullinux-signing")
    b = sub.add_parser("build")
    b.add_argument("--key", default="~/.schullinux-signing/update-signing.key")
    b.add_argument("--out", default=str(ROOT / "agent-packages"))
    c = sub.add_parser("check")
    c.add_argument("--out", default=str(ROOT / "agent-packages"))
    args = parser.parse_args()
    return {"keygen": cmd_keygen, "build": cmd_build, "check": cmd_check}[args.cmd](args) or 0


if __name__ == "__main__":
    sys.exit(main())
