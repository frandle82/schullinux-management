#!/usr/bin/env python3
"""Baut, signiert und prüft Agent-Pakete (docs/UPDATE_SECURITY.md). Nur Standardbibliothek und openssl.

  agentpkg.py keygen [--dir ~/.schullinux-signing]      Signaturschlüssel erzeugen (privat nur lokal, nie ins Repository)
  agentpkg.py build  [--key DATEI] [--out agent-packages] Paket aus client/ bauen und signieren
  agentpkg.py check  [--out agent-packages]             Pakete prüfen: Signatur, Prüfsummen, Übereinstimmung mit client/
  agentpkg.py deb    [--key DATEI] [--out agent-packages] Installationspaket schullinux-client_VERSION_all.deb bauen und signieren
  agentpkg.py debcheck [--out agent-packages]           .deb prüfen: Aufbau, Signatur, Übereinstimmung mit client/
"""
import argparse, gzip, hashlib, importlib.machinery, importlib.util, io, json, os, re, subprocess, sys, tarfile, tempfile, zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRUST = ROOT / "deployment" / "trust"
DEV_KEYS = ROOT / "deployment" / "dev-keys.txt"  # Kennungen reiner Entwicklungsschlüssel: sie signieren Testpakete, nie ein Release
RELEASE_KEYS = ROOT / "deployment" / "release-keys.txt"  # Erlaubnisliste: nur diese Kennungen dürfen ein Release signieren (leer, bis ein Release-Schlüssel freigegeben ist)


def key_list(path, required=False):
    try:
        return {line.split("#")[0].strip() for line in path.read_text().splitlines() if line.split("#")[0].strip()}
    except OSError:
        if required:
            sys.exit(f"deployment/{path.name} fehlt; ohne diese Liste ist kein Release-Bau möglich.")
        return set()


def dev_key_ids():
    return key_list(DEV_KEYS)


def refuse_key_in_repository(key):
    """Private Schlüssel gehören nie in das Repository (auch nicht ignoriert): Pfade unterhalb der Projektwurzel werden abgelehnt."""
    resolved = Path(key).expanduser().resolve()
    for ancestor in (resolved, *resolved.parents):
        # Dateisystemvergleich statt Zeichenfolge (macOS ignoriert Groß-/Kleinschreibung); jeder Git-Arbeitsbaum zählt als Repository.
        if ancestor.exists() and (os.path.samefile(ancestor, ROOT) or (ancestor / ".git").exists()):
            sys.exit(f"{key} liegt im Repository. Private Schlüssel gehören außerhalb (z. B. ~/.schullinux-signing, besser ein Hardwaretoken).")


def refuse_dev_key_for_release(identifier, release):
    if not release:
        return
    if identifier in dev_key_ids():
        sys.exit(f"Der Schlüssel {identifier} ist ein Entwicklungsschlüssel (deployment/dev-keys.txt) und signiert kein Release. Release-Schlüssel erzeugen: agentpkg.py keygen --role release")
    if identifier not in key_list(RELEASE_KEYS, required=True):
        sys.exit(f"Der Schlüssel {identifier} steht nicht in deployment/release-keys.txt (Erlaubnisliste für Release-Schlüssel, Freigabe durch Andreas).")


def release_ids():
    """Kennungen, die ein Release signieren und auf Geräten Vertrauensanker sein dürfen. Die Entwicklungsliste (zugleich Sperrliste) hat Vorrang."""
    return key_list(RELEASE_KEYS, required=True) - dev_key_ids()


def foreign_anchors():
    """(Datei, Kennung) aller Schlüssel in deployment/trust/, die ein Release nicht ausliefern darf. Gezählt wird der Inhalt, nicht der Dateiname."""
    allowed, bad = release_ids(), []
    for pub in sorted(TRUST.glob("*.pub")):
        try:
            identifier = updater.key_id(pub.read_bytes())
        except (updater.UpdateError, OSError):
            identifier = None
        if identifier not in allowed or pub.stem != identifier:
            bad.append((pub.name, identifier))
    return bad


def anchor_problem(name, identifier):
    if identifier in dev_key_ids():
        return f"deployment/trust/{name}: Entwicklungsschlüssel darf in einem Release kein Vertrauensanker sein (widerrufen und entfernen, siehe docs/UPDATE_SECURITY.md)"
    return f"deployment/trust/{name}: kein freigegebener Release-Schlüssel (deployment/release-keys.txt; Dateiname = Kennung)"


def refuse_foreign_anchors_for_release(release):
    if release and foreign_anchors():
        sys.exit("; ".join(anchor_problem(*item) for item in foreign_anchors()))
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
    refuse_key_in_repository(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(directory, 0o700)  # ein schon vorhandener, offener Ordner wird nicht übernommen
    release = args.role == "release"
    key = directory / ("release-signing.key" if release else "update-signing.key")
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
    if release:
        # Release-Schlüssel: öffentlicher Teil in den Vertrauensordner und, nach Freigabe durch Andreas, in deployment/release-keys.txt (Rotation siehe docs/UPDATE_SECURITY.md); der private Teil verlässt die Signaturstation nicht.
        print(f"Privater Release-Schlüssel: {key} (offline sichern, niemals ins Repository, niemals weitergeben)\nÖffentlicher Schlüssel: {TRUST / (identifier + '.pub')} (ins Repository)\nKennung: {identifier} (nach Freigabe in deployment/release-keys.txt eintragen)")
    else:
        # Entwicklungsschlüssel für Testpakete: Kennung von Hand in deployment/dev-keys.txt eintragen; `check --release` verlangt, dass seine .pub vor einem Release wieder aus deployment/trust/ verschwindet.
        print(f"Privater Entwicklungsschlüssel: {key}\nÖffentlicher Schlüssel: {TRUST / (identifier + '.pub')}\nKennung: {identifier} (kein Release-Schlüssel; in deployment/dev-keys.txt eintragen und vor dem Release aus deployment/trust/ entfernen)")


def cmd_build(args):
    key = Path(args.key).expanduser()
    refuse_key_in_repository(key)
    public = subprocess.run(["openssl", "ec", "-in", str(key), "-pubout"], check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
    identifier = updater.key_id(public)
    release = getattr(args, "release", False) is True
    refuse_dev_key_for_release(identifier, release)
    if not (TRUST / f"{identifier}.pub").is_file():
        sys.exit("Der öffentliche Schlüssel dieses Signaturschlüssels fehlt in deployment/trust/.")
    # Jedes Release widerruft alle Entwicklungsschlüssel: Ein Gerät, das eine Version überspringt, erhält den Widerruf sonst nie.
    revoke = sorted(set(args.revoke or []) | (dev_key_ids() if release else set()))
    for item in revoke:
        if not re.fullmatch(r"[0-9a-f]{16}", item) or item == identifier:
            sys.exit(f"--revoke {item}: keine gültige Schlüsselkennung (16 Hexzeichen) oder der eigene Signaturschlüssel.")
        if (TRUST / f"{item}.pub").exists():
            sys.exit(f"Der widerrufene Schlüssel {item} liegt noch in deployment/trust/: zuerst entfernen (sonst vertrauen ihm neue Clients wieder).")
    refuse_foreign_anchors_for_release(release)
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
    for name in ("profil-einspielen.sh", "profilctl", "schulprofil.service", "lightdm-reset.conf"):
        files[LIBDIR + "profil/" + name] = ((ROOT / "deployment" / "client" / name).read_bytes(), 0o644)
    files["usr/sbin/schullinux-client-setup"] = ((ROOT / "client" / "schullinux-client-setup").read_bytes(), 0o755)
    files[LIBDIR + "schullinux_school.py"] = ((ROOT / "client" / "schullinux_school.py").read_bytes(), 0o644)
    files["usr/bin/schullinux-setup-gui"] = ((ROOT / "client" / "schullinux-setup-gui").read_bytes(), 0o755)
    files["usr/share/applications/schullinux-setup.desktop"] = ((ROOT / "client" / "desktop" / "schullinux-setup.desktop").read_bytes(), 0o644)
    files["usr/share/polkit-1/actions/de.schullinux.setup.policy"] = ((ROOT / "client" / "desktop" / "de.schullinux.setup.policy").read_bytes(), 0o644)
    files["usr/lib/systemd/system/schullinux-autosetup.service"] = ((ROOT / "client" / "desktop" / "schullinux-autosetup.service").read_bytes(), 0o644)
    files["usr/lib/systemd/system/schullinux-firstboot.service"] = ((ROOT / "client" / "desktop" / "schullinux-firstboot.service").read_bytes(), 0o644)
    return files


# Aus dem Setup-Paket (onboarding.personal_package) liegt autosetup.json bei: dann richtet sich der Computer selbst ein. Ohne die Datei geschieht nichts.
POSTINST = b"""#!/bin/sh
set -e
if [ "$1" = configure ] && [ -f /etc/schullinux/autosetup.json ] && [ -d /run/systemd/system ]; then
 rm -f /run/schullinux-autosetup.jsonl
 systemctl daemon-reload || true
 systemctl restart --no-block schullinux-autosetup.service || true
fi
"""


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
    control_entries = [("./", b"", 0o755, True), ("./control", control, 0o644, False), ("./md5sums", md5, 0o644, False), ("./postinst", POSTINST, 0o755, False)]
    data = [("./" + n if not n.startswith("./") else n, d, m, dr) for n, d, m, dr in data_entries]
    return ar_archive([("debian-binary", b"2.0\n"), ("control.tar.gz", gz_tar(control_entries)), ("data.tar.gz", gz_tar(data))])


def cmd_deb(args):
    key = Path(args.key).expanduser()
    refuse_key_in_repository(key)
    public = subprocess.run(["openssl", "ec", "-in", str(key), "-pubout"], check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
    refuse_dev_key_for_release(updater.key_id(public), getattr(args, "release", False) is True)
    if not (TRUST / f"{updater.key_id(public)}.pub").is_file():
        sys.exit("Der öffentliche Schlüssel dieses Signaturschlüssels fehlt in deployment/trust/.")
    refuse_foreign_anchors_for_release(getattr(args, "release", False) is True)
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
    release = getattr(args, "release", False) is True
    problems = 0
    if release and not any(deb.name.split("_")[1] == client_version() for deb in debs):
        problems += 1
        print(f"FEHLER Für die Version {client_version()} liegt kein Installationspaket vor")
    for deb in debs:
        sig = Path(str(deb) + ".sig")
        identifier = verify_detached(deb, sig) if sig.is_file() else None
        stale = deb.read_bytes() != build_deb(deb.name.split("_")[1]) if deb.name.split("_")[1] == client_version() else False
        foreign = bool(release and identifier and identifier not in release_ids())
        if foreign:
            kind = "Entwicklungsschlüssel" if identifier in dev_key_ids() else "nicht freigegebenem Schlüssel"
            print(f"FEHLER {deb.name}: mit {kind} {identifier} signiert; für ein Release mit dem Release-Schlüssel neu bauen oder entfernen")
        if not identifier or stale or foreign:
            problems += 1
        print(("OK  " if identifier and not stale and not foreign else "FEHLER ") + deb.name + (f" (Schlüssel {identifier})" if identifier else " Signatur ungültig") + (" weicht von client/ ab: neu bauen" if stale else ""))
    return 1 if problems else 0


def package_dirs(out):
    return sorted(path for path in Path(out).glob("*.*.*") if path.is_dir())


def cmd_check(args):
    problems = 0
    release = getattr(args, "release", False) is True
    if release:
        for item in foreign_anchors():
            problems += 1
            print("FEHLER " + anchor_problem(*item))
        if not (Path(args.out) / agent_version()).is_dir():
            problems += 1
            print(f"FEHLER Für die Agent-Version {agent_version()} liegt kein Paket vor")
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
                if release and identifier not in release_ids():
                    kind = "Entwicklungsschlüssel" if identifier in dev_key_ids() else "nicht freigegebenem Schlüssel"
                    raise updater.UpdateError("dev_key", f"mit {kind} {identifier} signiert; für ein Release neu mit dem Release-Schlüssel bauen")
                if release and manifest["version"] == agent_version():  # ausgelieferte Vertrauensbasis und Widerrufe des aktuellen Pakets
                    shipped = {x["path"]: (Path(work) / x["path"]).read_bytes() for x in manifest["files"] if x["path"].startswith("trust-")}
                    if shipped != {"trust-" + pub.name: pub.read_bytes() for pub in TRUST.glob("*.pub")}:
                        raise updater.UpdateError("trust", "Vertrauensschlüssel im Paket weichen von deployment/trust/ ab: Paket neu bauen")
                    if dev_key_ids() - set(manifest.get("revoke_keys", [])):
                        raise updater.UpdateError("revoke", "Das Paket widerruft die Entwicklungsschlüssel nicht (deployment/dev-keys.txt): mit --release neu bauen")
            print(f"OK  {directory.name} (Schlüssel {identifier})")
        except (updater.UpdateError, OSError) as error:
            problems += 1
            old = getattr(args, "release", False) is True and directory.name != agent_version() and getattr(error, "code", "") == "signature"
            print(f"FEHLER {directory.name}: {error}" + (" (altes Paket: vor dem Release aus agent-packages/ entfernen, docs/RELEASING.md)" if old else ""))
        except (tarfile.TarError, zlib.error, EOFError, ValueError, KeyError) as error:  # beschädigtes Archiv oder Manifest (C17-046)
            problems += 1
            print(f"FEHLER {directory.name}: Paket beschädigt ({error})")
    if not package_dirs(args.out):
        print("Kein Paket vorhanden")
        problems += 1
    return 1 if problems else 0


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen")
    k.add_argument("--dir", default="~/.schullinux-signing")
    k.add_argument("--role", choices=("dev", "release"), default="dev", help="release: Schlüssel für Veröffentlichungen (Standard dev: nur Tests)")
    b = sub.add_parser("build")
    b.add_argument("--key", default="~/.schullinux-signing/update-signing.key")
    b.add_argument("--out", default=str(ROOT / "agent-packages"))
    b.add_argument("--release", action="store_true", help="Release-Bau: lehnt Entwicklungsschlüssel ab")
    b.add_argument("--revoke", action="append", metavar="KENNUNG", help="Signaturschlüssel widerrufen (mehrfach möglich); dessen .pub muss aus deployment/trust/ entfernt sein")
    c = sub.add_parser("check")
    c.add_argument("--out", default=str(ROOT / "agent-packages"))
    c.add_argument("--release", action="store_true", help="Release-Prüfung: Pakete mit Entwicklungsschlüssel gelten als Fehler")
    d = sub.add_parser("deb")
    d.add_argument("--key", default="~/.schullinux-signing/update-signing.key")
    d.add_argument("--out", default=str(ROOT / "agent-packages"))
    d.add_argument("--release", action="store_true", help="Release-Bau: lehnt Entwicklungsschlüssel ab")
    e = sub.add_parser("debcheck")
    e.add_argument("--out", default=str(ROOT / "agent-packages"))
    e.add_argument("--release", action="store_true", help="Release-Prüfung: aktuelles Paket mit Entwicklungsschlüssel gilt als Fehler")
    args = parser.parse_args()
    return {"keygen": cmd_keygen, "build": cmd_build, "check": cmd_check, "deb": cmd_deb, "debcheck": cmd_debcheck}[args.cmd](args) or 0


if __name__ == "__main__":
    sys.exit(main())
