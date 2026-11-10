#!/usr/bin/env python3
"""Fail closed if anything listens on 8011 (including IPv6/wildcard listeners)."""
import socket
import sys

listeners = []
try:
    for family, address in [(socket.AF_INET, ('0.0.0.0', 8011)), (socket.AF_INET6, ('::', 8011))]:
        try:
            sock = socket.socket(family, socket.SOCK_STREAM)
        except OSError:
            if family == socket.AF_INET6:
                continue
            raise
        listeners.append(sock)
        if family == socket.AF_INET6:
            sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        sock.bind(address)
    print('Port 8011 is free. Port 8000 is not touched.')
except OSError as error:
    sys.exit(f'Cannot reserve port 8011: {error}. No services were changed.')
finally:
    for sock in listeners:
        sock.close()
