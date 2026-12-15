#!/usr/bin/env python3
"""Control the phone from the PC for unattended tests: reboot, bootloader (fastboot), recovery, power off.

  phonectl.py status                       where the phone is: ios (answers over USB), fastboot, or not found
  phonectl.py ping|reboot|bootloader|recovery|poweroff
  phonectl.py wait ios|fastboot [SECONDS]  wait until the phone is there (default 180 s)

Running iOS: the command goes as one UDP datagram "SWEETCTL <key> <command>" to 192.168.7.2:5141 over the USB link
(kernel side: xnu/patches-11215/sweet_usbctl.c, needs the boot-arg sweetctl=<key>). The key comes from $SWEETCTL_KEY
or --key. Run it where the USB link is (WSL with usbipd, see docs/IOS18.md).

In fastboot: reboot / bootloader / recovery go through fastboot ($FASTBOOT, else fastboot or fastboot.exe on PATH).
The Xiaomi bootloader has no power-off command: poweroff is refused there (hold the power key instead).

Python standard library only. Exit status 0 = done, 1 = failed, 2 = usage.
"""
import argparse
import os
import shutil
import socket
import subprocess
import sys
import time

PHONE = (os.environ.get('PHONECTL_HOST', '192.168.7.2'), int(os.environ.get('PHONECTL_PORT', '5141')))
COMMANDS = ('ping', 'reboot', 'bootloader', 'recovery', 'poweroff')


def fastboot_bin():
    fb = os.environ.get('FASTBOOT') or shutil.which('fastboot') or shutil.which('fastboot.exe')
    return fb


def fastboot(*args, timeout=20):
    fb = fastboot_bin()
    if not fb:
        return None
    try:
        r = subprocess.run([fb, *args], capture_output=True, text=True, timeout=timeout)
    except (subprocess.TimeoutExpired, OSError):     # OSError: $FASTBOOT points nowhere / not runnable here
        return None
    return r


def in_fastboot():
    r = fastboot('devices', timeout=10)
    return bool(r and r.returncode == 0 and 'fastboot' in r.stdout)


def send(key, command, timeout=3.0):
    """The phone's answer ('OK ...' / 'ERR ...'), or None if nothing answered."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(('SWEETCTL %s %s\n' % (key, command)).encode('ascii'), PHONE)
        data, _ = s.recvfrom(256)
        return data.decode('ascii', 'replace').strip()
    except OSError:
        return None
    finally:
        s.close()


def status(key):
    if key and send(key, 'ping', timeout=2.0) == 'OK pong':
        return 'ios'
    if in_fastboot():
        return 'fastboot'
    return 'not found'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--key', default=os.environ.get('SWEETCTL_KEY', ''), help='the sweetctl= boot-arg key ($SWEETCTL_KEY)')
    ap.add_argument('command', choices=COMMANDS + ('status', 'wait'))
    ap.add_argument('rest', nargs='*')
    a = ap.parse_args(argv)

    if a.command == 'status':
        print(status(a.key))
        return 0
    if a.command == 'wait':
        if not a.rest or a.rest[0] not in ('ios', 'fastboot'):
            ap.error('wait ios|fastboot [SECONDS]')
        deadline = time.time() + (float(a.rest[1]) if len(a.rest) > 1 else 180.0)
        while time.time() < deadline:
            if status(a.key) == a.rest[0]:
                print(a.rest[0])
                return 0
            time.sleep(3)
        print('timeout waiting for %s' % a.rest[0], file=sys.stderr)
        return 1

    where = status(a.key)
    if where == 'ios':
        answer = send(a.key, a.command)
        print(answer or 'no answer (the phone may already be going down)')
        return 0 if answer and answer.startswith('OK') else 1
    if where == 'fastboot':
        if a.command == 'poweroff':
            print('the bootloader has no power-off command: hold the power key, or "reboot" and power off from iOS',
                  file=sys.stderr)
            return 1
        if a.command == 'ping':
            print('fastboot')
            return 0
        args = {'reboot': ('reboot',), 'bootloader': ('reboot', 'bootloader'), 'recovery': ('reboot', 'recovery')}
        r = fastboot(*args[a.command])
        print((r.stderr + r.stdout).strip() if r else 'fastboot did not answer')
        return 0 if r and r.returncode == 0 else 1
    print('phone not found: no answer over USB (key set? boot-arg sweetctl=? link up?) and not in fastboot',
          file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
