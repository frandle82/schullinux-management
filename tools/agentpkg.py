#!/usr/bin/env python3
"""Baut, signiert und prüft Agent-Pakete (docs/UPDATE_SECURITY.md). Nur Standardbibliothek und openssl.

  agentpkg.py keygen [--dir ~/.schullinux-signing]      Signaturschlüssel erzeugen (privat nur lokal, nie ins Repository)
  agentpkg.py build  [--key DATEI] [--out agent-packages] Paket aus client/ bauen und signieren
  agentpkg.py check  [--out agent-packages]             Pakete prüfen: Signatur, Prüfsummen, Übereinstimmung mit client/
  agentpkg.py deb    [--key DATEI] [--out agent-packages] Installationspaket schullinux-client_VERSION_all.deb bauen und signieren
  agentpkg.py debcheck [--out agent-packages]           .deb prüfen: Aufbau, Signatur, Übereinstimmung mit client/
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
    os.chmod(directory, 0o700)  # ein schon vorhandener, offener Ordner wird nicht übernommen
    key = directory / "update-signing.key"
    if key.exists():
        sys.exit(f"{key} existiert bereits und wird nicht überschrieben.")
    old_umask = os.umask(0o077)  # der Schlüssel entsteht nie lesbar für andere
    try:
        subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(key)], check=True)
    finally:
        os.umask(old_umask)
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
    revoke = sorted(set(args.revoke or []))
    for item in revoke:
        if not re.fullmatch(r"[0-9a-f]{16}", item) or item == identifier:
            sys.exit(f"--revoke {item}: keine gültige Schlüsselkennung (16 Hexzeichen) oder der eigene Signaturschlüssel.")
        if (TRUST / f"{item}.pub").exists():
            sys.exit(f"Der widerrufene Schlüssel {item} liegt noch in deployment/trust/: zuerst entfernen (sonst vertrauen ihm neue Clients wieder).")
    names, _ = build_files()
    files = {n: source_of(n).read_bytes() for n in names}
    for pub in sorted(TRUST.glob("*.pub")):  # alle vertrauten Schlüssel gehen mit, damit neue Clients dieselbe Vertrauensbasis haben
        files["trust-" + pub.name] = pub.read_bytes()
    version = agent_version()
    released = os.environ.get("SOURCE_DATE", "") or __import__("datetime").date.today().isoformat()
    manifest = json.dumps(make_manifest(files, version, identifier, released, revoke), indent=1, sort_keys=True).encode() + b"\n"
    out = Path(args.out) / version
    out.mkdir(parents=True, exist_ok=True)
    (out / "package.tar.gz").write_bytes(deterministic_tar(files))
    (out / "manifest.json").write_bytes(manifest)
    (out / "manifest.sig").write_bytes(sign(key, manifest))
    print(f"Paket {version} gebaut und signiert (Schlüssel {identifier}): {out}")


CLIENT_SCRIPTS = ("install-agent-client.sh", "install-maintenance-client.sh", "install-transfer-client.sh", "schullinux-agent", "schullinux-helper",
                  "schullinux-session-agent", "schullinux-unlock", "schullinux-updater", "schullinux-maint", "schullinux-maint-gate",
                  "schullinux-internet", "schullinux-transfer-sync", "schullinux-setup-helper")
DEB_DEPENDS = ("python3 (>= 3.10), python3-gi, gir1.2-gst-plugins-bad-1.0, gstreamer1.0-plugins-base, gstreamer1.0-plugins-good, gstreamer1.0-plugins-bad, "
               "gstreamer1.0-plugins-ugly, gstreamer1.0-nice, gstreamer1.0-x, gir1.2-gtk-3.0, policykit-1 | pkexec, openssl, openssh-server, nftables, systemd, util-linux, sudo, ca-certificates, xdg-utils")
LIBDIR = "usr/lib/schullinux-client/"


def tar_entry(archive, name, data=b"", mode=0o644, directory=False):
    info = tarfile.TarInfo(name + ("/" if directory else ""))
    info.type = tarfile.DIRTYPE if directory else tarfile.REGTYPE
    info.size, info.mtime, info.mode, info.uid, info.gid, info.uname, info.gname = (0 if directory else len(data)), 0, mode, 0, 0, "root", "root"
    archive.addfile(info, None if directory else io.BytesIO(data))


def gz_tar(entries):
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.GNU_FORMAT) as archive:
        for name, data, mode, directory in entries:
            tar_entry(archive, name, data, mode, directory)
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0, compresslevel=9) as handle:
        handle.write(raw.getvalue())
    return out.getvalue()


def ar_archive(members):
    out = b"!<arch>\n"
    for name, data in members:
        out += f"{name + '/':<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(data):<10}`\n".encode() + data + (b"\n" if len(data) % 2 else b"")
    return out


def client_version():
    return (ROOT / "VERSION").read_text().strip()


def deb_payload():
    files = {LIBDIR + n: ((ROOT / "client" / n).read_bytes(), 0o755) for n in CLIENT_SCRIPTS}
    for unit in sorted((ROOT / "client" / "units").iterdir()):
        files[LIBDIR + "units/" + unit.name] = (unit.read_bytes(), 0o644)
    for pub in sorted(TRUST.glob("*.pub")):
        files[LIBDIR + "trust/" + pub.name] = (pub.read_bytes(), 0o644)
    files["usr/sbin/schullinux-client-setup"] = ((ROOT / "client" / "schullinux-client-setup").read_bytes(), 0o755)
    files[LIBDIR + "schullinux_school.py"] = ((ROOT / "client" / "schullinux_school.py").read_bytes(), 0o644)
    files["usr/bin/schullinux-setup-gui"] = ((ROOT / "client" / "schullinux-setup-gui").read_bytes(), 0o755)
    files["usr/share/applications/schullinux-setup.desktop"] = ((ROOT / "client" / "desktop" / "schullinux-setup.desktop").read_bytes(), 0o644)
    files["usr/share/polkit-1/actions/de.schullinux.setup.policy"] = ((ROOT / "client" / "desktop" / "de.schullinux.setup.policy").read_bytes(), 0o644)
    files["usr/lib/systemd/system/schullinux-firstboot.service"] = ((ROOT / "client" / "desktop" / "schullinux-firstboot.service").read_bytes(), 0o644)
    return files


def build_deb(version):
    files = deb_payload()
    dirs = sorted({"/".join(n.split("/")[:i]) for n in files for i in range(1, len(n.split("/")))})
    data_entries = [(d, b"", 0o755, True) for d in dirs] + [(n, d, m, False) for n, (d, m) in sorted(files.items())]
    md5 = "".join(f"{hashlib.md5(d).hexdigest()}  {n}\n" for n, (d, _) in sorted(files.items())).encode()
    size = sum(len(d) for d, _ in files.values()) // 1024 + 1
    control = (f"Package: schullinux-client\nVersion: {version}\nSection: admin\nPriority: optional\nArchitecture: all\nInstalled-Size: {size}\n"
               f"Depends: {DEB_DEPENDS}\nMaintainer: SchulLinux <noreply@schullinux.invalid>\n"
               "Description: SchulLinux Client-Einrichtung\n Installiert den SchulLinux-Agenten samt Wartungs-, Update- und Dateiuebertragungskomponenten.\n"
               " Einrichtung: Menue Anwendungen, System, SchulLinux Einrichtung (oder sudo schullinux-client-setup)\n").encode()
    control_entries = [("./", b"", 0o755, True), ("./control", control, 0o644, False), ("./md5sums", md5, 0o644, False)]
    data = [("./" + n if not n.startswith("./") else n, d, m, dr) for n, d, m, dr in data_entries]
    return ar_archive([("debian-binary", b"2.0\n"), ("control.tar.gz", gz_tar(control_entries)), ("data.tar.gz", gz_tar(data))])


def cmd_deb(args):
    key = Path(args.key).expanduser()
    public = subprocess.run(["openssl", "ec", "-in", str(key), "-pubout"], check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
    if not (TRUST / f"{updater.key_id(public)}.pub").is_file():
        sys.exit("Der öffentliche Schlüssel dieses Signaturschlüssels fehlt in deployment/trust/.")
    version = client_version()
    out = Path(args.out) / "client"
    out.mkdir(parents=True, exist_ok=True)
    deb = out / f"schullinux-client_{version}_all.deb"
    raw = build_deb(version)
    deb.write_bytes(raw)
    Path(str(deb) + ".sig").write_bytes(sign(key, raw))
    Path(str(deb) + ".sha256").write_text(f"{hashlib.sha256(raw).hexdigest()}  {deb.name}\n")
    print(f"Installationspaket gebaut und signiert: {deb}")


def verify_detached(path, signature):
    for pub in sorted(TRUST.glob("*.pub")):
        done = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(pub), "-signature", str(signature), str(path)], capture_output=True)
        if done.returncode == 0:
            return pub.stem
    return None


def cmd_debcheck(args):
    debs = sorted((Path(args.out) / "client").glob("schullinux-client_*_all.deb"))
    if not debs:
        print("Kein Installationspaket vorhanden")
        return 1
    problems = 0
    for deb in debs:
        sig = Path(str(deb) + ".sig")
        identifier = verify_detached(deb, sig) if sig.is_file() else None
        stale = deb.read_bytes() != build_deb(deb.name.split("_")[1]) if deb.name.split("_")[1] == client_version() else False
        if not identifier or stale:
            problems += 1
        print(("OK  " if identifier and not stale else "FEHLER ") + deb.name + (f" (Schlüssel {identifier})" if identifier else " Signatur ungültig") + (" weicht von client/ ab: neu bauen" if stale else ""))
    return 1 if problems else 0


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
    b.add_argument("--revoke", action="append", metavar="KENNUNG", help="Signaturschlüssel widerrufen (mehrfach möglich); dessen .pub muss aus deployment/trust/ entfernt sein")
    c = sub.add_parser("check")
    c.add_argument("--out", default=str(ROOT / "agent-packages"))
    d = sub.add_parser("deb")
    d.add_argument("--key", default="~/.schullinux-signing/update-signing.key")
    d.add_argument("--out", default=str(ROOT / "agent-packages"))
    e = sub.add_parser("debcheck")
    e.add_argument("--out", default=str(ROOT / "agent-packages"))
    args = parser.parse_args()
    return {"keygen": cmd_keygen, "build": cmd_build, "check": cmd_check, "deb": cmd_deb, "debcheck": cmd_debcheck}[args.cmd](args) or 0


if __name__ == "__main__":
    sys.exit(main())
