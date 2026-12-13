#!/bin/bash
# Installiert den ausschließlich für SFTP bestimmten Austauschkanal auf Xubuntu-Clients.
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo 'Als root ausführen'; exit 1; }
key_file=${1:-}
if [[ -n "$key_file" && ( ! -f "$key_file" || ! -r "$key_file" ) ]]; then
 echo "Öffentliche Schlüsseldatei nicht lesbar: $key_file" >&2
 exit 1
fi
if [[ -n "$key_file" ]] && ! ssh-keygen -lf "$key_file" >/dev/null; then
 echo 'Keine gültige öffentliche SSH-Schlüsseldatei.' >&2
 exit 1
fi
install -d -m 755 -o root -g root /srv/schullinux-transfer
install -d -m 750 -o slmc-transfer -g slmc-transfer /srv/schullinux-transfer/unterricht /srv/schullinux-transfer/abgabe 2>/dev/null || {
 useradd --system --home /srv/schullinux-transfer --shell /usr/sbin/nologin slmc-transfer
 install -d -m 750 -o slmc-transfer -g slmc-transfer /srv/schullinux-transfer/unterricht /srv/schullinux-transfer/abgabe
}
[[ ! -L /home/schueler && ! -L /home/schueler/Unterricht && ! -L /home/schueler/Abgabe ]] || { echo "Unsichere Verzeichnisse"; exit 1; }
! pgrep -u schueler >/dev/null || { echo "Schüler vor Installation abmelden"; exit 1; }
install -d -m 755 /home/schueler/Unterricht /home/schueler/Abgabe
chown -h schueler:schueler /home/schueler/Unterricht /home/schueler/Abgabe
install -d -m 755 -o root -g root /etc/ssh/authorized_keys
if [[ -n "$key_file" ]]; then
 install -m 600 -o slmc-transfer -g slmc-transfer "$key_file" /etc/ssh/authorized_keys/slmc-transfer
elif [[ ! -e /etc/ssh/authorized_keys/slmc-transfer ]]; then
 install -m 600 -o slmc-transfer -g slmc-transfer /dev/null /etc/ssh/authorized_keys/slmc-transfer
fi
# sshd prüft diese Datei mit den Rechten des Transferkontos. Daher muss sie
# diesem Konto gehören, während das Elternverzeichnis root-kontrolliert bleibt.
chown slmc-transfer:slmc-transfer /etc/ssh/authorized_keys/slmc-transfer
chmod 600 /etc/ssh/authorized_keys/slmc-transfer
install -d -m 755 /usr/local/libexec
cat >/usr/local/libexec/schullinux-transfer-sync <<'EOF'
#!/usr/bin/python3
# Open directories and files without following symlinks. Never write through
# an existing destination inode; publish a new file by atomic rename.
import os, stat, pwd, secrets, shutil, fcntl
def directory(path):
    fd=os.open("/",os.O_RDONLY|os.O_DIRECTORY)
    try:
        for part in path.strip("/").split("/"):
            nxt=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            os.close(fd); fd=nxt
        return fd
    except BaseException:
        os.close(fd); raise
def copy(src,dst,owner):
    a=directory(src); b=directory(dst)
    try:
        for name in os.listdir(a):
            if name.startswith("."): continue
            try:
                fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=a)
            except OSError: continue
            with os.fdopen(fd,"rb") as inp:
                st=os.fstat(inp.fileno())
                if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size>100*1024*1024: continue
                tmp=".sync-"+secrets.token_hex(16)
                try:
                    out=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=b)
                    with os.fdopen(out,"wb") as target:
                        remaining=st.st_size
                        while remaining:
                            chunk=inp.read(min(remaining,1048576))
                            if not chunk: break
                            target.write(chunk); remaining-=len(chunk)
                        if remaining: continue
                        os.fchown(target.fileno(),owner.pw_uid,owner.pw_gid)
                        os.fchmod(target.fileno(),0o640)
                    os.replace(tmp,name,src_dir_fd=b,dst_dir_fd=b)
                finally:
                    try: os.unlink(tmp,dir_fd=b)
                    except FileNotFoundError: pass
    finally:
        os.close(a); os.close(b)
with open("/run/lock/schullinux-transfer.lock","a") as lock:
    fcntl.flock(lock,fcntl.LOCK_EX)
    copy("/srv/schullinux-transfer/unterricht","/home/schueler/Unterricht",pwd.getpwnam("schueler"))
    copy("/home/schueler/Abgabe","/srv/schullinux-transfer/abgabe",pwd.getpwnam("slmc-transfer"))
EOF
chmod 750 /usr/local/libexec/schullinux-transfer-sync
cat >/etc/systemd/system/schullinux-transfer-sync.service <<'EOF'
[Service]
Type=oneshot
ExecStart=/usr/local/libexec/schullinux-transfer-sync
EOF
cat >/etc/systemd/system/schullinux-transfer-sync.timer <<'EOF'
[Timer]
OnBootSec=1min
OnUnitActiveSec=1min
[Install]
WantedBy=timers.target
EOF
cat >/etc/ssh/sshd_config.d/schullinux-transfer.conf <<'EOF'
Match User slmc-transfer
  ChrootDirectory /srv/schullinux-transfer
  ForceCommand internal-sftp
  AuthorizedKeysFile /etc/ssh/authorized_keys/slmc-transfer
  PasswordAuthentication no
  DisableForwarding yes
  AllowTcpForwarding no
  X11Forwarding no
  PermitTTY no
Match all
EOF
systemctl daemon-reload
systemctl enable --now schullinux-transfer-sync.timer
sshd -t
systemctl reload ssh
if [[ -z "$key_file" ]]; then
 echo 'Vorhandener Schlüssel wurde beibehalten. Für eine Ersteinrichtung: sudo install -m 600 -o slmc-transfer -g slmc-transfer KEYDATEI /etc/ssh/authorized_keys/slmc-transfer'
else
 echo 'SFTP-Transferkonto und Schlüsselzugang eingerichtet.'
fi
