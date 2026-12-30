# GLaDOS — Hands-free Home Assistant Voice 
Assistant

A fully local, wake-word-driven 
voice assistant for Home Assistant running on
 a
MacBook Pro (glados). Say **"GLaDOS"** + 
your question (e.g. *"GLaDOS, what time
is i
t?"*) and get a spoken answer in a GLaDOS voi
ce — no Assist panel, no
push-to-talk, no 
cloud STT/LLM round-trips.

## Architecture
 at a glance

```
┌───────
──────┐   mic audio    ┌─�
�──────────────�
�─┐  forward   ┌───────�
�──────────────�
�
│ always_     │ ───────�
��─────► │ Home Assistant   │
 ─────────► │ wake_word
_satellite  │
│ listening.py│         
       │ Assist pipeline  │            �
� (wyoming, :10203)    │
│ (client)    �
�� ◄─────────────
 │ "GLaDOS"         │ ◄─────�
��─── │ oww "glados" model   │
└
──────┬──────┘   
TTS audio    └─────────�
�────────┘  detect    │ +
 whisper verify     │
       │ play     
                              STT/LLM/TTS    
└──────────────
────────┘
       ▼      
                                             
     ┌────────────�
��─────────┐
   paired s
peaker       stt: faster-whisper :10201      
        │ OmniVoice TTS :10205 │
   (per
 input source)   llm: qwen via LM Studio     
            │ (GLaDOS voice clone) │
   
                     tts: omnivoice "glados" 
                │ Piper fallback       │

                        (fast when omnivoice
 is off)            └───────�
��──────────────�
��
                                         
        ┌───────────�
��──────────────�
��───────┐
                 
                                │ memory.md
 + memory_server :20209 │
                
                                 │  → sen
sor.glados_memory → prompt │
           
                                      └─�
��──────────────�
��──────────────�
��──┘
```

## Documentation

| Doc
 | Contents |
|-----|----------|
| [voice/R
EADME.md](voice/README.md) | Multi-source I/O
 pairing, the memory/context system, HAOS-VM 
deployment, tools, launchd plists |
| [docs/
architecture.md](docs/architecture.md) | Comp
onents, data flow, and how a request travels 
end-to-end |
| [docs/wake-word.md](docs/wake
-word.md) | Custom "glados" model, three-gate
 verification design, bugs fixed |
| [docs/v
oice-tts.md](docs/voice-tts.md) | OmniVoice G
LaDOS-clone TTS (current) + Piper fallback, h
istory |
| [docs/setup.md](docs/setup.md) | 
launchd services, restart/update commands, fi
le layout |
| [docs/networking.md](docs/netw
orking.md) | UniFi VLANs, why glados lives on
 the IOT segment, IOT devices (Govee/Levoit) 
|
| [docs/troubleshooting.md](docs/troublesh
ooting.md) | Known issues, symptoms, and fixe
s |

## Repository layout

```
voice/   
                          host-side scripts (
listener, memory, satellite)
custom_componen
ts/glados_memory/   HA integration — deploy
 inside the HAOS VM
vm/                     
           QEMU HAOS VM runner + voice relay 
+ serial helper
tools/                      
       VM serial-console tools (vmsh, vmdeliv
er)
launchd/                           launc
hd service plists
docs/                     
         architecture / wake-word / TTS / net
working docs
```

## Status

- ✅ Wake 
word detection + 3-gate verification (custom 
openWakeWord model, two-stage
  whisper, nea
r-miss gate — the 2026-11-14 fix for over-t
riggering)
- ✅ STT / LLM / TTS all local (
faster-whisper, qwen via LM Studio, OmniVoice
)
- ✅ Multi-source I/O: parallel mic/speak
er pairs with aligned routing
  (headset mic
 → headset audio, built-in → built-in), h
ot-plug — see
  [voice/README.md](voice/RE
ADME.md#multi-source-inputoutput)
- ✅ Pers
istent memory/context: `memory.md` + CLI + au
to-learn, injected into
  every prompt via `
sensor.glados_memory` — see
  [voice/READM
E.md](voice/README.md#memory--context-system)

- ✅ Auto-restart services via launchd; cl
ient reconnects on its own
- ✅ Relocated t
o the new UniFi network; IOT devices discover
ed (5 Govee lights) —
  see [networking](d
ocs/networking.md)
- ⚠️ Levoit purifier:
 vSync (VeSync) cloud login still to be compl
eted in the HA UI
- ⚠️ Bluetooth headset
 audio is flaky — see [troubleshooting](doc
s/troubleshooting.md#bluetooth-headset-flakin
ess)
- ⚠️ UniFi gateway has intermittent
 full-network outages — see [networking](do
cs/networking.md#unifi-gateway-flakiness)

