#!/usr/bin/env python
"""Set or change the password for the web app."""
from getpass import getpass

import config_vidsync as config
from auth import save_password

MIN_LENGTH = 8

if __name__ == '__main__':
    password = getpass("New password: ")
    if len(password) < MIN_LENGTH:
        raise SystemExit(f"The password must have at least {MIN_LENGTH} characters. Nothing was changed.")
    if getpass("Type it again: ") != password:
        raise SystemExit("The passwords don't match. Nothing was changed.")
    save_password(config.AUTH_FILE, password)
    print(f"Password saved to {config.AUTH_FILE}. Restart app.py to use it.")
