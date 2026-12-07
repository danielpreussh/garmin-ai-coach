"""Create or refresh the local Garmin token store."""

import os
import sys
from getpass import getpass
from pathlib import Path

from garminconnect import Garmin


def main() -> None:
    """Log in interactively and save tokens for the local MCP server."""
    tokenstore = os.getenv("GARMINTOKENS", "~/.garminconnect")
    email = input("Garmin Connect email: ").strip()
    password = getpass("Garmin Connect password: ")
    client = Garmin(
        email,
        password,
        prompt_mfa=lambda: input("Garmin MFA code: ").strip(),
    )
    client.login(tokenstore=tokenstore)
    sys.stdout.write(f"Garmin tokens saved to {Path(tokenstore).expanduser()}\n")


if __name__ == "__main__":
    main()
