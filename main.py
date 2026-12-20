"""Single CLI entrypoint running the 4-agent orchestrator + orbital dashboard together.

Usage:
  python main.py --demo      # Run immediately with realistic live simulated market data
  python main.py --paper     # Run 24/7 live against Alpaca Paper Trading + LLM API
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal

import uvicorn

from config import Settings
from core.event_bus import EventBus
from core.logging_setup import setup_logging
from core.orchestrator import TradingOrchestrator
from dashboard.server import create_app


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Autonomous 24/7 4-Agent US Stock Trading Desk (Alpaca Paper + Orbital Dashboard)"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--demo",
        action="store_true",
        help="Run with realistic simulated live market data (no API keys required)",
    )
    mode.add_argument(
        "--paper",
        action="store_true",
        help="Run live against Alpaca Paper Trading API using credentials in .env",
    )
    parser.add_argument("--host", type=str, default=None, help="Dashboard bind host (default from .env)")
    parser.add_argument("--port", type=int, default=None, help="Dashboard port (default 8000)")
    return parser.parse_args()


async def run_system(args: argparse.Namespace) -> None:
    settings = Settings()
    if args.demo:
        settings.demo_mode = True
    elif args.paper:
        settings.demo_mode = False

    # CLI flags override env. Otherwise Settings already honors PORT, then
    # DASHBOARD_PORT, then 8000, and binds 0.0.0.0 whenever PORT is set.
    if args.host:
        settings.dashboard_host = args.host
    if args.port:
        settings.dashboard_port = args.port

    logger = setup_logging(settings.log_level, settings.log_dir)

    if not settings.demo_mode and not settings.alpaca_configured:
        logger.warning(
            "ALPACA_API_KEY / ALPACA_SECRET_KEY not set in .env! "
            "Pass --demo to run the live simulator, or configure .env for --paper."
        )

    mode_label = "DEMO" if settings.demo_mode else "PAPER"
    bus = EventBus(mode=mode_label)
    orchestrator = TradingOrchestrator(settings=settings, event_bus=bus)
    app = create_app(event_bus=bus, orchestrator=orchestrator)

    uv_config = uvicorn.Config(
        app=app,
        host=settings.dashboard_host,
        port=settings.dashboard_port,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(uv_config)

    loop = asyncio.get_running_loop()

    def _handle_shutdown() -> None:
        logger.info("Shutdown signal received — stopping orchestrator & dashboard...")
        orchestrator.stop()
        server.should_exit = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _handle_shutdown)
        except NotImplementedError:
            pass

    logger.info(
        "Orbital Trading Desk Dashboard available at http://%s:%d (mode=%s)",
        "127.0.0.1" if settings.dashboard_host == "0.0.0.0" else settings.dashboard_host,
        settings.dashboard_port,
        mode_label,
    )

    orch_task = asyncio.create_task(orchestrator.run_forever(), name="trading_orchestrator")
    try:
        await server.serve()
    finally:
        orchestrator.stop()
        orch_task.cancel()
        try:
            await orch_task
        except asyncio.CancelledError:
            pass


def main() -> None:
    args = parse_args()
    asyncio.run(run_system(args))


if __name__ == "__main__":
    main()
