#!/usr/bin/env python3
"""Deliver a file into the Glados HAOS VM via the serial console, in short chunks.

Usage: vmdeliver.py <local_file> <remote_path_in_vm> [docker_container]
Copies to <remote_path_in_vm>, and if docker_container is given, also
docker cp's it into that container at the same path.
"""
import base64
import socket
import sys
import time

CHUNK = 250
DELAY = 0.12


def rd(s, dur):
    out = b""
    end = time.time() + dur
    s.settimeout(0.4)
    while time.time() < end:
        try:
            c = s.recv(8192)
        except socket.timeout:
            continue
        except OSError:
            break
        if not c:
            break
        out += c
    return out


def send(s, line, settle=0.25):
    s.sendall((line + "\n").encode())
    return rd(s, settle)


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    local, remote = sys.argv[1], sys.argv[2]
    container = sys.argv[3] if len(sys.argv) > 3 else None

    data = open(local, "rb").read()
    b64 = base64.b64encode(data).decode()
    chunks = [b64[i:i + CHUNK] for i in range(0, len(b64), CHUNK)]

    s = socket.create_connection(("127.0.0.1", 18804), timeout=10)
    rd(s, 5)
    ok = False
    for _ in range(5):
        s.sendall(b"\n")
        b = rd(s, 4)
        if b"# " in b:
            ok = True
            break
        if b"login:" in b:
            s.sendall(b"root\n")
            if b"# " in rd(s, 8):
                ok = True
                break
    if not ok:
        print("NO SHELL")
        sys.exit(1)

    tmp = remote + ".b64"
    send(s, "rm -f " + tmp, 0.3)
    for ch in chunks:
        send(s, "echo '" + ch + "' >> " + tmp, DELAY)
    send(s, "base64 -d " + tmp + " > " + remote + " && rm -f " + tmp, 1.0)

    # verify size
    out = send(s, "wc -c < " + remote, 1.0)
    got = bytes(c for c in out if 48 <= c <= 57)
    size_ok = got.decode() == str(len(data)) if got else False
    if not size_ok:
        print("SIZE MISMATCH: expected", len(data), "got", got.decode() or "?")
        s.close()
        sys.exit(1)

    if container:
        send(s, "docker cp " + remote + " " + container + ":" + remote, 3.0)
        print("copied to container", container)

    s.close()
    print("OK", len(data), "bytes ->", remote)


if __name__ == "__main__":
    main()