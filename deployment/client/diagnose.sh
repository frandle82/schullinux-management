#!/bin/bash
findmnt /
free -h
df -h /
id schueler
systemctl status lightdm schulprofil schullinux-transfer-sync.timer --no-pager || true
dpkg --audit
ss -lntup | grep -E '53317|:22 ' || true
