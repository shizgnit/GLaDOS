#!/usr/bin/env python3
# Voice satellite relay for the Glados VM:
# core inside the VM reaches loopback-bound Mac satellites via 10.0.2.2 (SLIRP host).
# Satellites bind 127.0.0.1, so forward 0.0.0.0:2020x -> 127.0.0.1:1020x.
import socket, threading, time

FORWARDS = {
    20200: ("127.0.0.1", 10200),  # piper
    20201: ("127.0.0.1", 10201),  # faster-whisper
    20203: ("127.0.0.1", 10203),  # openwakeword
    20205: ("127.0.0.1", 10205),  # omnivoice-glados
}

def pipe(src, dst):
    try:
        while True:
            b = src.recv(65536)
            if not b:
                break
            dst.sendall(b)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        try:
            dst.close()
        except OSError:
            pass

def handle(client, target):
    try:
        up = socket.create_connection(target, timeout=5)
    except OSError:
        client.close()
        return
    threading.Thread(target=pipe, args=(client, up), daemon=True).start()
    threading.Thread(target=pipe, args=(up, client), daemon=True).start()

def serve(lport, target):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", lport))
    srv.listen(16)
    print("relay %d -> %s:%d" % (lport, target[0], target[1]), flush=True)
    while True:
        c, _ = srv.accept()
        threading.Thread(target=handle, args=(c, target), daemon=True).start()

for lp, tgt in FORWARDS.items():
    threading.Thread(target=serve, args=(lp, tgt), daemon=True).start()
while True:
    time.sleep(3600)