#!/usr/bin/env python3
"""Wechsel vom Entwicklungs- zum Release-Schlüssel (docs/RELEASING.md). Nur Standardbibliothek, git und openssl.

  release_rotation.py bridge  --key DEV.key     --release-pub R.pub --staging ORDNER [--commit HEAD]
  release_rotation.py release --key RELEASE.key --release-pub R.pub --staging ORDNER [--commit HEAD]

bridge:  Paket und .deb mit dem Entwicklungsschlüssel signiert, liefern die Release-Schlüssel an Geräte aus, die bisher nur dem Entwicklungsschlüssel vertrauen.
release: mit dem Release-Schlüssel signiert, widerruft alle Schlüssel aus deployment/dev-keys.txt, ohne die damit signierten alten Pakete.

Gebaut wird aus dem angegebenen Commit in ORDNER/quelle (außerhalb jedes Git-Arbeitsbaums). Das Repository wird nur gelesen. Was zu übernehmen ist, steht in
ORDNER/ergebnis (neue und geänderte Dateien) und ORDNER/loeschen.txt. --release-pub ist mehrfach möglich (Reserveschlüssel).
"""
import argparse, hashlib, importlib.machinery, importlib.util, io, json, os, re, shutil, subprocess, sys, tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRIVATE = b"PRIVATE" + b" KEY-----"  # Ende der PEM-Kopfzeile; getrennt geschrieben, damit die Prüfung des Repositories diese Datei nicht meldet
WATCHED = ("agent-packages", "deployment/trust")

loader = importlib.machinery.SourceFileLoader("schullinux_updater_rotation", str(ROOT / "client" / "schullinux-updater"))
spec = importlib.util.spec_from_loader(loader.name, loader)
updater = importlib.util.module_from_spec(spec)
loader.exec_module(updater)


def die(message):
    sys.exit("Abbruch: " + message)


def git(repo, *args):
    done = subprocess.run(["git", "-C", str(repo), "-c", "core.autocrlf=false", "-c", "core.eol=lf", *args], capture_output=True)
    if done.returncode != 0:
        die("git " + args[0] + ": " + done.stderr.decode(errors="replace").strip()[-300:])
    return done.stdout


def inside(path, directory):
    """True, wenn path in directory liegt (Dateisystemvergleich; macOS ignoriert Groß-/Kleinschreibung)."""
    return any(p.exists() and os.path.samefile(p, directory) for p in (path, *path.parents))


def outside_git(path, repo, what):
    if inside(path, repo) or any((p / ".git").exists() for p in (path, *path.parents)):
        die(f"{what} {path} liegt in einem Git-Arbeitsbaum; das ist nur außerhalb zulässig.")


def prepare_staging(value, repo):
    staging = Path(value).expanduser().resolve()
    outside_git(staging, repo, "Der Staging-Ordner")
    if staging.exists() and (not staging.is_dir() or any(staging.iterdir())):
        die(f"Der Staging-Ordner {staging} ist nicht leer. Für jede Phase einen neuen Ordner angeben.")
    staging.mkdir(parents=True, exist_ok=True)
    return staging


def extract(repo, commit, tree):
    """git archive des Commits nach tree. Nur reguläre Dateien und Verzeichnisse (ein Release enthält keine Verknüpfungen)."""
    with tarfile.open(fileobj=io.BytesIO(git(repo, "archive", "--format=tar", commit))) as archive:
        for member in archive:
            parts = Path(member.name).parts
            if member.name.startswith("/") or ".." in parts or not (member.isreg() or member.isdir()):
                die("Unzulässiger Eintrag im Commit: " + member.name)
            target = tree.joinpath(*parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.extractfile(member).read())
            target.chmod(0o755 if member.mode & 0o100 else 0o644)


def id_list(path):
    try:
        return {line.split("#")[0].strip() for line in path.read_text().splitlines() if line.split("#")[0].strip()}
    except OSError:
        die(f"{path.name} fehlt im Commit.")


def public_key(path):
    """(Kennung, PEM) eines öffentlichen Schlüssels. Eine Datei mit privatem Schlüssel wird nie übernommen."""
    try:
        raw = Path(path).expanduser().read_bytes()
    except OSError as error:
        die(f"Öffentlicher Schlüssel nicht lesbar: {error}")
    if PRIVATE in raw:
        die(f"{path} enthält einen privaten Schlüssel. --release-pub erwartet nur den öffentlichen Teil (openssl ec -in SCHLÜSSEL -pubout).")
    try:
        identifier = updater.key_id(raw)
    except updater.UpdateError as error:
        die(f"{path}: {error}")
    return identifier, updater.openssl("pkey", "-pubin", "-pubout", data=raw)


def signed_by(data_path, signature, trust):
    """Kennung des Schlüssels aus trust, der die Signatur der Datei bestätigt, sonst None."""
    for identifier, key in updater.trusted_keys([trust]).items():
        done = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(key), "-signature", str(signature), str(data_path)], capture_output=True)
        if done.returncode == 0:
            return identifier
    return None


def packages(tree):
    """{Version: (Ordner, Manifest, signierender Schlüssel oder None)}."""
    found = {}
    for directory in sorted((tree / "agent-packages").glob("*.*.*")):
        if directory.is_dir() and updater.VERSION_RE.fullmatch(directory.name):
            try:
                manifest = json.loads((directory / "manifest.json").read_bytes())
                found[directory.name] = (directory, manifest, signed_by(directory / "manifest.json", directory / "manifest.sig", tree / "deployment" / "trust"))
            except (OSError, ValueError) as error:
                die(f"agent-packages/{directory.name} ist unlesbar: {error}")
    return found


def snapshot(tree):
    return {path.relative_to(tree).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for top in WATCHED for path in sorted((tree / top).rglob("*")) if path.is_file()}


def current_agent(tree):
    match = re.search(rb'^VERSION, PROTOCOL = "([0-9.]+)"', (tree / "client" / "schullinux-agent").read_bytes(), re.M)
    return match.group(1).decode() if match else die("Agent-Version im Commit nicht gefunden")


def require_newer(version, others):
    newest = max(others, key=updater.version_tuple, default=None)
    if newest and updater.version_tuple(version) <= updater.version_tuple(newest):
        die(f"Die Agent-Version {version} ist nicht höher als das vorhandene Paket {newest}. Geräte installieren nur höhere Versionen: "
            "VERSION in client/schullinux-agent erhöhen, committen und erneut aufrufen.")


def agentpkg(tree, date, *args):
    environment = {**os.environ, "SOURCE_DATE": date}
    done = subprocess.run([sys.executable, "-I", "-B", str(tree / "tools" / "agentpkg.py"), *args], env=environment, cwd=tree)
    if done.returncode != 0:
        die(f"agentpkg.py {args[0]} ist fehlgeschlagen (siehe Meldung oben).")


def run(args):
    repo = Path(args.repo).expanduser().resolve()
    commit = git(repo, "rev-parse", "--verify", "--end-of-options", args.commit + "^{commit}").decode().strip()
    key = Path(args.key).expanduser().resolve()
    staging = prepare_staging(args.staging, repo)
    outside_git(key, repo, "Der private Schlüssel")
    if inside(key, staging):
        die("Der private Schlüssel darf nicht im Staging-Ordner liegen.")
    if not key.is_file():
        die(f"Privater Schlüssel nicht gefunden: {key}")
    tree = staging / "quelle"
    tree.mkdir()
    extract(repo, commit, tree)
    date = os.environ.get("SOURCE_DATE") or git(repo, "log", "-1", "--format=%cd", "--date=short", commit).decode().strip()
    before = snapshot(tree)
    trust = tree / "deployment" / "trust"
    retired, allowed = id_list(tree / "deployment" / "dev-keys.txt"), id_list(tree / "deployment" / "release-keys.txt")

    anchors = {}
    for path in args.release_pub:
        identifier, pem = public_key(path)
        if identifier not in allowed or identifier in retired:
            die(f"Der Schlüssel {identifier} ist kein freigegebener Release-Schlüssel (deployment/release-keys.txt des Commits, nicht in dev-keys.txt).")
        anchors[identifier] = pem
    for identifier, pem in anchors.items():
        if not (trust / f"{identifier}.pub").exists():
            (trust / f"{identifier}.pub").write_bytes(pem)

    version = current_agent(tree)
    existing = packages(tree)
    old = [i for i in sorted(retired) if (trust / f"{i}.pub").is_file()]  # noch vertraute Entwicklungs- oder gesperrte Schlüssel

    reuse = False
    if args.phase == "bridge":
        if not old:
            die("Der Commit vertraut keinem Entwicklungsschlüssel mehr; eine Brücke ist nicht möglich.")
        require_newer(version, existing)
        agentpkg(tree, date, "build", "--key", str(key))
        agentpkg(tree, date, "deb", "--key", str(key))
        flags = []
    else:
        # Ohne Brücke könnte kein Gerät, das nur dem Entwicklungsschlüssel vertraut, das Release-Paket prüfen.
        if old:
            for identifier in anchors:
                if not any(signer in old and any(x["path"] == f"trust-{identifier}.pub" for x in manifest["files"]) for _, manifest, signer in existing.values()):
                    die(f"Brücke fehlt: Kein Paket im Commit liefert den Schlüssel {identifier} unter einem bisher vertrauten Schlüssel aus. "
                        "Zuerst Phase bridge ausführen, verteilen und das Ergebnis committen.")
        for identifier in retired:
            (trust / f"{identifier}.pub").unlink(missing_ok=True)
        kept = packages(tree)
        for name, (directory, _, signer) in kept.items():
            if signer is None:
                shutil.rmtree(directory)
        for deb in sorted((tree / "agent-packages" / "client").glob("schullinux-client_*_all.deb")):
            signature = Path(str(deb) + ".sig")
            if not signature.is_file() or signed_by(deb, signature, trust) is None:
                for path in (deb, signature, Path(str(deb) + ".sha256")):
                    path.unlink(missing_ok=True)
        revoke = [value for identifier in sorted(retired) for value in ("--revoke", identifier)]
        reuse = version in kept and kept[version][2] is not None
        if reuse:
            print(f"Paket {version} ist bereits mit einem Release-Schlüssel signiert und bleibt unverändert.")
        else:
            require_newer(version, existing)
            agentpkg(tree, date, "build", "--release", "--key", str(key), *revoke)
        agentpkg(tree, date, "deb", "--release", "--key", str(key))
        flags = ["--release"]

    deb_version = (tree / "VERSION").read_text().strip()
    deb = tree / "agent-packages" / "client" / f"schullinux-client_{deb_version}_all.deb"
    signers = {signed_by(deb, Path(str(deb) + ".sig"), trust)}
    if not reuse:
        signers.add(packages(tree)[version][2])
    if not signers <= (set(old) if args.phase == "bridge" else set(anchors)):
        die("--key passt nicht zur Phase: bridge erwartet einen Schlüssel aus dev-keys.txt, release einen der Schlüssel aus --release-pub.")
    agentpkg(tree, date, "check", *flags)
    agentpkg(tree, date, "debcheck", *flags)
    for path in staging.rglob("*"):
        if path.is_file() and PRIVATE in path.read_bytes():
            die(f"{path} enthält einen privaten Schlüssel. Den Staging-Ordner löschen und die Ursache klären.")

    after = snapshot(tree)
    changed = sorted(name for name, digest in after.items() if before.get(name) != digest)
    removed = sorted(name for name in before if name not in after)
    result = staging / "ergebnis"
    for name in changed:
        (result / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(tree / name, result / name)
    (staging / "loeschen.txt").write_text("".join(name + "\n" for name in removed))

    print(f"\nPhase {args.phase} aus Commit {commit} (Agent {version}, Datum {date}) geprüft. Das Repository wurde nicht verändert.")
    print("Übernahme in einem eigenen Commit:\n  cp -R " + str(result) + "/. " + str(repo) + "/")
    if removed:
        print(f"  git -C {repo} rm -r --quiet --pathspec-from-file={staging / 'loeschen.txt'}")
    print(f"  git -C {repo} add agent-packages deployment/trust")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("phase", choices=("bridge", "release"))
    parser.add_argument("--key", required=True, help="privater Signaturschlüssel der Phase (außerhalb jedes Git-Arbeitsbaums)")
    parser.add_argument("--release-pub", required=True, action="append", help="öffentlicher Release-Schlüssel; mehrfach möglich (Reserve)")
    parser.add_argument("--staging", required=True, help="neuer oder leerer Ordner außerhalb des Repositories")
    parser.add_argument("--commit", default="HEAD")
    parser.add_argument("--repo", default=str(ROOT))
    run(parser.parse_args(argv))
    return 0


if __name__ == "__main__":
    sys.exit(main())
