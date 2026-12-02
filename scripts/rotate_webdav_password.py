import getpass
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

prefix = Path("/data/data/com.termux/files/usr")
run_file = prefix / "etc/sv/rclone-webdav/run"
sv = prefix / "bin/sv"
env = os.environ.copy()
env["PREFIX"] = str(prefix)
env["SVDIR"] = str(prefix / "var/service")

def service_status():
    result = subprocess.run(
        [str(sv), "status", "rclone-webdav"],
        env=env, capture_output=True, text=True, timeout=5
    )
    return (result.stdout + result.stderr).strip()

def write_atomic(data, mode):
    fd, temp_name = tempfile.mkstemp(prefix=".run-", dir=str(run_file.parent))
    try:
        with os.fdopen(fd, "wb") as temp_file:
            temp_file.write(data)
        os.chmod(temp_name, mode)
        os.replace(temp_name, run_file)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)

status_before = service_status()
pid_match = re.search(r"\(pid ([0-9]+)\)", status_before)
if not status_before.startswith("run: rclone-webdav:") or not pid_match:
    print("WEBDAV_SERVICE_NOT_ACTIVE; no changes made")
    sys.exit(1)
old_pid = pid_match.group(1)

if not run_file.is_file():
    print("WEBDAV_RUN_CONFIG_MISSING; no changes made")
    sys.exit(1)

original = run_file.read_bytes()
try:
    text = original.decode("utf-8")
except UnicodeDecodeError:
    print("WEBDAV_CONFIG_ENCODING_UNSUPPORTED; no changes made")
    sys.exit(1)

if not re.search(r"serve\s+webdav", text):
    print("WEBDAV_COMMAND_NOT_RECOGNIZED; no changes made")
    sys.exit(1)

pass_pattern = re.compile(
    r"(--pass(?:=|\s+))(?:'[^']*'|\"(?:\\.|[^\"\\])*\"|[^\s#]+)"
)
matches = list(pass_pattern.finditer(text))
if len(matches) != 1:
    print("WEBDAV_PASSWORD_OPTION_NOT_UNIQUE; no changes made")
    sys.exit(1)

new_password = getpass.getpass("Nueva contraseña WebDAV (entrada oculta): ")
confirm = getpass.getpass("Repítela para confirmar: ")
if new_password != confirm:
    print("PASSWORDS_DO_NOT_MATCH; no changes made")
    sys.exit(1)
if not re.fullmatch(r"[A-Za-z0-9._-]{20,128}", new_password):
    print("Use 20-128 characters: letters, digits, dot, underscore, hyphen.")
    sys.exit(1)

updated = pass_pattern.sub(
    lambda match: match.group(1) + new_password, text, count=1
).encode("utf-8")
mode = stat.S_IMODE(run_file.stat().st_mode)
backup = run_file.with_name("run.password-backup-" + time.strftime("%Y%m%d-%H%M%S"))
fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "wb") as backup_file:
    backup_file.write(original)

write_atomic(updated, mode)
subprocess.run(
    [str(sv), "restart", "rclone-webdav"],
    env=env, capture_output=True, text=True, timeout=20
)

new_pid = None
for _ in range(20):
    status_after = service_status()
    pid_match = re.search(r"\(pid ([0-9]+)\)", status_after)
    if status_after.startswith("run: rclone-webdav:") and pid_match:
        new_pid = pid_match.group(1)
        if new_pid != old_pid:
            break
    time.sleep(0.5)

if new_pid == old_pid or new_pid is None:
    write_atomic(original, mode)
    subprocess.run(
        [str(sv), "restart", "rclone-webdav"],
        env=env, capture_output=True, text=True, timeout=20
    )
    print("RESTART_FAILED; previous configuration restored")
    sys.exit(1)

print("WEBDAV_PASSWORD_UPDATED")
