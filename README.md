# GLaDOS — Hands-free Home Assistant Voice 

Assistant

A fully local, wake-word-drive
n 
voice assistant for Home Assistant runnin
g on
 a
MacBook Pro (glados). Say **"GLaDOS
"** + 
your question (e.g. *"GLaDOS, what ti
me
is i
t?"*) and get a spoken answer in a 
GLaDOS voi
ce — no Assist panel, no
push-
to-talk, no 
cloud STT/LLM round-trips.

#
# Architecture
 at a glance

```
┌─�
�─────
──────┐   mic
 audio    ┌─�
�───────
───────�
�─┐  forward 
  ┌───────�
�───�
�──────────�
�
│ 
always_     │ ───────�
�
�─────► │ Home Assistant   �
�
 ─────────► │ wake_w
ord
_satellite  │
│ listening.py│    
     
       │ Assist pipeline  │       
     �
� (wyoming, :10203)    │
│ (
client)    �
�� ◄──────�
��──────
 │ "GLaDOS"         �
�� ◄─────�
��─── │
 oww "glados" model   │
└
────�
��─┬──────┘   
TTS audio  
  └─────────�
�─�
�──────┘  detect    │ +
 whi
sper verify     │
       │ play     
  
                            STT/LLM/TTS    

└──────────────

────────┘
       ▼    
  
                                         
    
     ┌──────────�
��─�
��─────────�
�
   paired s
peaker       stt: faster-whis
per :10201      
        │ OmniVoice TTS :
10205 │
   (per
 input source)   llm: qwe
n via LM Studio     
            │ (GLaDOS
 voice clone) │
   
                     
tts: omnivoice "glados" 
                │
 Piper fallback       │

                
        (fast when omnivoice
 is off)       
     └───────�
��─�
�────────────�
�
�
                                        
 
        ┌──────────�
���
��──────────�
�───�
��───────┐

                 
                        
        │ memory.md
 + memory_server :2020
9 │
                
                    
             │  → sen
sor.glados_memory 
→ prompt │
           
                
                      └─�
��──
────────────�
��
��──────────────�
��
��──┘
```

## Documentation


| Doc
 | Contents |
|-----|----------|

| [voice/R
EADME.md](voice/README.md) | Mult
i-source I/O
 pairing, the memory/context sy
stem, HAOS-VM 
deployment, tools, launchd pl
ists |
| [docs/
architecture.md](docs/archi
tecture.md) | Comp
onents, data flow, and ho
w a request travels 
end-to-end |
| [docs/w
ake-word.md](docs/wake
-word.md) | Custom "g
lados" model, three-gate
 verification desig
n, bugs fixed |
| [docs/v
oice-tts.md](docs
/voice-tts.md) | OmniVoice G
LaDOS-clone TTS
 (current) + Piper fallback, h
istory |
| [
docs/setup.md](docs/setup.md) | 
launchd ser
vices, restart/update commands, fi
le layout
 |
| [docs/networking.md](docs/netw
orking.
md) | UniFi VLANs, why glados lives on
 the 
IOT segment, IOT devices (Govee/Levoit) 
|

| [docs/scene-webhooks.md](docs/scene-webhooks.md) | Activate any scene from a plain URL (webhook automation) |
| [docs/troubleshooting.md](docs/troubleshooting.md) | Known issues, symptoms, and fixes |

## Repository layout

```
voice/  
 
                          host-side script
s (
listener, memory, satellite)
custom_com
ponen
ts/glados_memory/   HA integration —
 deploy
 inside the HAOS VM
vm/            
         
           QEMU HAOS VM runner + v
oice relay 
+ serial helper
tools/         
             
       VM serial-console tools
 (vmsh, vmdeliv
er)
launchd/               
            launc
hd service plists
docs/  
                   
         architecture / 
wake-word / TTS / net
working docs
```

#
# Status

- ✅ Wake 
word detection + 3-g
ate verification (custom 
openWakeWord model
, two-stage
  whisper, nea
r-miss gate — 
the 2026-11-14 fix for over-t
riggering)
- 
✅ STT / LLM / TTS all local (
faster-whisp
er, qwen via LM Studio, OmniVoice
)
- ✅ M
ulti-source I/O: parallel mic/speak
er pairs
 with aligned routing
  (headset mic
 → h
eadset audio, built-in → built-in), h
ot-p
lug — see
  [voice/README.md](voice/RE
AD
ME.md#multi-source-inputoutput)
- ✅ Pers

istent memory/context: `memory.md` + CLI + au

to-learn, injected into
  every prompt via
 `
sensor.glados_memory` — see
  [voice/R
EADM
E.md](voice/README.md#memory--context-s
ystem)

- ✅ Auto-restart services via lau
nchd; cl
ient reconnects on its own
- ✅ R
elocated t
o the new UniFi network; IOT devi
ces discover
ed (5 Govee lights) —
  see 
[networking](d
ocs/networking.md)
- ⚠️ 
Levoit purifier:
 vSync (VeSync) cloud login
 still to be compl
eted in the HA UI
- ⚠�
�� Bluetooth headset
 audio is flaky — see
 [troubleshooting](doc
s/troubleshooting.md#
bluetooth-headset-flakin
ess)
- ⚠️ UniF
i gateway has intermittent
 full-network out
ages — see [networking](do
cs/networking.m
d#unifi-gateway-flakiness)



