#!/usr/bin/env python3
"""Run with this app stopped for a consistent database + image snapshot."""
import argparse
import shutil
import sqlite3
import os
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('source', type=Path)
parser.add_argument('destination', type=Path)
args = parser.parse_args()
os.umask(0o077)
if not (args.source / 'assistant.sqlite3').is_file():
    parser.error('Source database does not exist.')
args.destination.mkdir(parents=True, exist_ok=False)
with sqlite3.connect(args.source / 'assistant.sqlite3') as source:
    with sqlite3.connect(args.destination / 'assistant.sqlite3') as target:
        source.backup(target)
shutil.copytree(args.source / 'images', args.destination / 'images')
if (args.source / 'inbox-files').is_dir():
    shutil.copytree(args.source / 'inbox-files', args.destination / 'inbox-files')
print(f'Backup saved to {args.destination}')
