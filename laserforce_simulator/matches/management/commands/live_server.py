"""LIVE-08: ``python manage.py live_server``: the process that holds shared games."""

from __future__ import annotations

import asyncio
from argparse import ArgumentParser
from typing import Any

from django.core.management.base import BaseCommand

from matches.live_server.server import LiveServer


class Command(BaseCommand):
    help = "Run the game server for shared games (LIVE-08), beside the web app."

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("--host", default="127.0.0.1")
        parser.add_argument("--port", type=int, default=8001)

    def handle(self, *args: Any, **options: Any) -> None:
        async def run() -> None:
            server = await LiveServer().listen(options["host"], options["port"])
            self.stdout.write(f"Game server on {options['host']}:{options['port']}")
            await server.serve_forever()

        try:
            asyncio.run(run())
        except KeyboardInterrupt:
            pass
