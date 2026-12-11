#!/bin/bash
# QEMU runner for the Glados HA VM (managed by launchd agent homeassistant.glados-vm)
DIR=/Users/codeneko/ha-vm
cd "$DIR" || exit 1
# If an instance is already running, nothing to do
if pgrep -x qemu-system-aarch64 > /dev/null 2>&1; then
  exit 0
fi
/opt/homebrew/bin/qemu-system-aarch64 \
  -machine virt,accel=hvf -cpu host -m 8192 -smp 4 \
  -drive if=pflash,format=raw,readonly=on,file=/opt/homebrew/share/qemu/edk2-aarch64-code.fd \
  -drive if=pflash,format=raw,file=$DIR/vars.fd \
  -drive file=$DIR/haos.qcow2,if=virtio,format=qcow2 \
  -netdev user,id=n0,hostfwd=tcp::8123-:8123,hostfwd=tcp:127.0.0.1:18123-:8123,hostfwd=tcp:127.0.0.1:18812-:18555 \
  -device virtio-net-pci,netdev=n0 -display none \
  -serial telnet:127.0.0.1:18804,server=on,wait=off \
  >> $DIR/qemu.log 2>&1