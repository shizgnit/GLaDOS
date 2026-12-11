#!/usr/bin/env python3
"""Run a command inside the Glados HAOS VM via its serial console (telnet 127.0.0.1:18804).

Usage: vmsh.py "<command>" [timeout_seconds]
"""
import socket
import sys
import time
import random


def rd(s, dur):
    out = b""
    end = time.time() + dur
    s.settimeout(0.5)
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


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    cmd = sys.argv[1]
    wait = int(sys.argv[2]) if len(sys.argv) > 2 else 60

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

    mk = ("ZZ%dZZ" % random.randint(10000, 99999)).encode()
    s.sendall((cmd + " ; echo " + mk.decode() + "\n").encode())
    out = b""
    end = time.time() + wait
    while time.time() < end:
        try:
            c = s.recv(8192)
        except socket.timeout:
            if mk in out:
                time.sleep(1)
                out += rd(s, 2)
                break
            continue
        except OSError:
            break
        if not c:
            break
        out += c
        if mk in out:
            time.sleep(1)
            out += rd(s, 2)
            break
    s.close()
    txt = out.decode(errors="replace")
    lines = [l for l in txt.split("\n") if "Processing" not in l and mk.decode() not in l]
    sys.stdout.write("\n".join(lines).strip() + "\n")


if __name__ == "__main__":
    main()