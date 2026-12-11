#!/usr/bin/env python3
import socket, time, sys, random, base64

def rd(s, dur):
    out = b""
    end = time.time() + dur
    while time.time() < end:
        try:
            c = s.recv(8192)
        except socket.timeout:
            continue
        if not c:
            break
        out += c
    return out

s = socket.create_connection(("127.0.0.1", 18804), timeout=10)
s.settimeout(5)
rd(s, 8)
ok = False
for i in range(5):
    s.sendall(b"\n")
    b = rd(s, 5)
    if b"# " in b:
        ok = True; break
    if b"login:" in b:
        s.sendall(b"root\n")
        if b"# " in rd(s, 8):
            ok = True; break
if not ok:
    print("NO SHELL"); sys.exit(1)
print("SHELL OK")

def run(cmd, wait=60):
    mk = ("ZZ%dZZ" % random.randint(10000, 99999)).encode()
    s.sendall((cmd + " ; echo " + mk.decode() + "\n").encode())
    out = b""
    end = time.time() + wait
    while time.time() < end:
        try:
            c = s.recv(8192)
        except socket.timeout:
            if mk in out:
                time.sleep(2)
                out += rd(s, 3)
                break
            continue
        if not c:
            break
        out += c
        if mk in out:
            time.sleep(2)
            out += rd(s, 3)
            break
    txt = out.decode(errors="replace")
    lines = [l for l in txt.split("\n") if "Processing" not in l and "ZZ" not in l]
    clean = "\n".join(lines).strip()
    sys.stdout.write("\n$ " + cmd[:105] + "\n" + (clean[:2200] if clean else "[empty]") + "\n--MK--\n")
    sys.stdout.flush()

probe = '''import asyncio, json, sys
from homeassistant.core import HomeAssistant
hass = sys.argv and None
'''
probe2 = '''import asyncio
from homeassistant.components.conversation import agent_manager
import homeassistant
async def main():
    from homeassistant import core as ha_core
    print("cannot reach hass from here")
'''
run("docker exec homeassistant sh -c 'grep -n \"converse\\|process\" /usr/src/homeassistant/homeassistant/components/conversation/websocket_api.py | head -8'", 30)
run("docker exec homeassistant sh -c 'python -c \"from home_assistant_intents import get_intents; i=get_intents(\\\"en\\\"); names=[n for n in i.intents if \\\"turn\\\" in n]; print(len(i.intents), names[:8])\"'", 60)
s.close()
print("DONE")