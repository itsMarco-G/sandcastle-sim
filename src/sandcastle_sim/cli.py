"""sandcastle-sim — command-line entry point.

Two layers:

* **Subcommands** wrap the workflow:
  * ``up`` — start Mosquitto + Home Assistant containers
  * ``bootstrap`` — onboard HA + create areas + mint long-lived token
  * ``sim`` — run the device simulator + floor-plan GUI (foreground)
  * ``mcp`` — run the MCP server (foreground)
  * ``status`` — show what's running on the demo's ports
  * ``down`` — stop the containers
  * ``agent`` — run a single prompt through the built-in Ollama+MCP agent

* **Bare invocation** ``sandcastle-sim "turn off the kitchen light"``
  is shorthand for ``sandcastle-sim agent "turn off the kitchen light"``.
  It's the dev-friendly path: pip-install the kit, run one prompt,
  see it work.

The CLI is deliberately small — most subcommands shell out to
docker-compose or to module entry points. It's a thin convenience
layer, not a daemon.
"""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
from importlib import resources
from pathlib import Path
from typing import Any, List, Optional


def _data_path(*parts: str) -> Path:
    """Return the absolute path to a file shipped inside the package."""
    base = resources.files("sandcastle_sim").joinpath("data")
    p = base
    for part in parts:
        p = p.joinpath(part)
    return Path(str(p))


def _running_in_repo_checkout() -> bool:
    """Heuristic: are we in a git checkout of this repo?

    True when ``cwd/docker-compose.yml`` exists alongside an
    ``ha-config/`` directory. False for a pip-installed user.
    """
    cwd = Path.cwd()
    return (cwd / "docker-compose.yml").is_file() and (cwd / "ha-config").is_dir()


def _ensure_workdir(workdir: Path) -> Path:
    """Bootstrap a writable workdir for compose + HA config + Mosquitto.

    Pip-installed users don't have the repo's top-level files. We
    materialise a minimal layout in either the user's cwd or
    ``~/.local/share/sandcastle-sim``: copy the seed
    docker-compose.yml, ha_config/, mosquitto/ from package data.
    Idempotent — only copies missing files, never overwrites.
    """
    workdir.mkdir(parents=True, exist_ok=True)
    seeds = _data_path("seeds")

    targets = {
        seeds / "docker-compose.yml": workdir / "docker-compose.yml",
        seeds / "ha_config" / "configuration.yaml": workdir / "ha-config" / "configuration.yaml",
        seeds / "ha_config" / "scenes.yaml": workdir / "ha-config" / "scenes.yaml",
        seeds / "mosquitto" / "config" / "mosquitto.conf": workdir / "mosquitto" / "config" / "mosquitto.conf",
    }
    for src, dst in targets.items():
        if dst.exists():
            continue
        if not src.exists():
            print(f"warning: package seed missing at {src}", file=sys.stderr)
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        print(f"  + {dst.relative_to(workdir)}")

    return workdir


def _resolve_workdir(workdir_arg: Optional[str]) -> Path:
    """Pick the right working directory based on context.

    Order:
      1. Explicit --workdir arg wins.
      2. If we're in a repo checkout (top-level docker-compose.yml
         + ha-config/), use cwd.
      3. Else use ~/.local/share/sandcastle-sim and seed it.
    """
    if workdir_arg:
        return Path(workdir_arg).resolve()
    if _running_in_repo_checkout():
        return Path.cwd()
    return Path.home() / ".local" / "share" / "sandcastle-sim"


def _port_open(port: int, host: str = "127.0.0.1") -> bool:
    """Return True if a TCP listener is bound to (host, port)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.3)
    try:
        s.connect((host, port))
        return True
    except (ConnectionRefusedError, socket.timeout, OSError):
        return False
    finally:
        s.close()


# --------------------------------------------------------------------------- #
# Subcommand handlers                                                         #
# --------------------------------------------------------------------------- #


def cmd_up(args: argparse.Namespace) -> int:
    """Start Mosquitto + HA containers via docker compose."""
    workdir = _resolve_workdir(args.workdir)
    if not _running_in_repo_checkout():
        print(f"sandcastle-sim: using workdir {workdir}")
        _ensure_workdir(workdir)

    cmd = ["docker", "compose", "up", "-d"]
    print(f"$ {' '.join(cmd)}  (in {workdir})")
    return subprocess.call(cmd, cwd=str(workdir))


def cmd_down(args: argparse.Namespace) -> int:
    """Stop Mosquitto + HA containers (volumes preserved)."""
    workdir = _resolve_workdir(args.workdir)
    cmd = ["docker", "compose", "down"]
    print(f"$ {' '.join(cmd)}  (in {workdir})")
    return subprocess.call(cmd, cwd=str(workdir))


def cmd_bootstrap(args: argparse.Namespace) -> int:
    """Onboard HA, create areas, mint a long-lived token, set up MQTT.

    Idempotent — re-runs are safe and skip already-done steps.
    """
    # The bootstrap script is shipped as scripts/bootstrap_ha.py at
    # the repo root for editable users. For pip-installed users we'd
    # ship it inside the package; expose either path.
    workdir = _resolve_workdir(args.workdir)
    repo_script = Path.cwd() / "scripts" / "bootstrap_ha.py"
    if repo_script.is_file():
        # Editable / repo checkout — use the script as-is.
        print(f"$ python {repo_script}  (in {workdir})")
        return subprocess.call(
            [sys.executable, str(repo_script)],
            cwd=str(workdir),
        )

    # Pip-installed users: import the module form.
    from . import bootstrap as bootstrap_mod  # type: ignore[attr-defined]
    return bootstrap_mod.main([])


def cmd_sim(args: argparse.Namespace) -> int:
    """Run the device simulator + floor-plan GUI server (foreground)."""
    workdir = _resolve_workdir(args.workdir)
    env = os.environ.copy()
    # Ensure .env loads from the workdir's dotfile if present.
    if (workdir / ".env").is_file():
        env.setdefault("DOTENV_PATH", str(workdir / ".env"))

    print(f"sandcastle-sim sim   (workdir {workdir})")
    print("  GUI:           http://localhost:8766")
    print("  demo trigger:  POST http://localhost:8766/api/demo/trigger")
    print("  Ctrl-C to stop.\n")
    cmd = [sys.executable, "-m", "sandcastle_sim.simulator.main"]
    return subprocess.call(cmd, cwd=str(workdir), env=env)


def cmd_mcp(args: argparse.Namespace) -> int:
    """Run the smart-home MCP server (foreground)."""
    workdir = _resolve_workdir(args.workdir)
    env = os.environ.copy()
    if (workdir / ".env").is_file():
        # Source vars from .env so HA_URL / HA_TOKEN are available.
        for line in (workdir / ".env").read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    print(f"sandcastle-sim mcp   (workdir {workdir})")
    print("  MCP:    http://localhost:8765/mcp/")
    print("  events: http://localhost:8765/events  (SSE)")
    print("  Ctrl-C to stop.\n")
    cmd = [sys.executable, "-m", "sandcastle_sim.mcp_server.server"]
    return subprocess.call(cmd, cwd=str(workdir), env=env)


def cmd_status(_args: argparse.Namespace) -> int:
    """Print which Sandcastle ports are reachable."""
    checks = [
        ("Mosquitto",     1883),
        ("Home Assistant", 8123),
        ("MCP server",    8765),
        ("Simulator+GUI", 8766),
        ("Ollama",        11434),
    ]
    print("Sandcastle Sim — port status")
    print("-" * 40)
    for label, port in checks:
        on = _port_open(port)
        marker = "UP  " if on else "DOWN"
        print(f"  [{marker}] {label:18}  127.0.0.1:{port}")
    return 0


def cmd_agent(args: argparse.Namespace) -> int:
    """Run a single prompt through the built-in Ollama + MCP agent.

    The CLI agent is a minimal reference, not a production tool.
    See docs/integrating-your-agent.md for connecting your own
    agent to the same MCP surface.
    """
    from .agent import run_one_shot

    if not args.prompt:
        print("error: agent requires a prompt", file=sys.stderr)
        return 2
    prompt = " ".join(args.prompt)

    if not _port_open(8765):
        print(
            "MCP server isn't running on :8765.\n"
            "Start it in another terminal: sandcastle-sim mcp",
            file=sys.stderr,
        )
        return 1
    if not _port_open(11434):
        print(
            "Ollama isn't running on :11434.\n"
            "Install Ollama (https://ollama.com), then run: ollama serve",
            file=sys.stderr,
        )
        return 1

    print(f"> {prompt}")
    result = run_one_shot(
        prompt,
        mcp_url=args.mcp_url,
        ollama_base_url=args.ollama_base_url,
        model=args.model,
        max_iterations=args.max_iterations,
        quiet=args.quiet,
    )
    if result.error:
        print(f"\nerror: {result.error}", file=sys.stderr)
        return 1
    print()
    print(result.response_text)
    if args.verbose:
        print(
            f"\n(used {result.iterations} iteration(s), "
            f"{len(result.tool_calls)} tool call(s))",
            file=sys.stderr,
        )
    return 0


# --------------------------------------------------------------------------- #
# Argparse plumbing                                                           #
# --------------------------------------------------------------------------- #


def _add_workdir_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--workdir",
        default=None,
        help=(
            "Where to find / create docker-compose.yml + ha-config/. "
            "Defaults to cwd if it looks like a repo checkout, else "
            "~/.local/share/sandcastle-sim."
        ),
    )


def _add_agent_args(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--mcp-url", default="http://localhost:8765/mcp/",
        help="Sandcastle MCP server URL (default: %(default)s)",
    )
    p.add_argument(
        "--ollama-base-url", default="http://localhost:11434/v1",
        help="Ollama OpenAI-compat endpoint (default: %(default)s)",
    )
    p.add_argument(
        "--model", default=os.environ.get("SANDCASTLE_MODEL", "gemma3:4b"),
        help="Ollama model id (default: %(default)s; override via SANDCASTLE_MODEL)",
    )
    p.add_argument(
        "--max-iterations", type=int, default=6,
        help="Max LLM iterations per turn (default: %(default)s)",
    )
    p.add_argument(
        "-q", "--quiet", action="store_true",
        help="Don't print the live tool-call trace",
    )
    p.add_argument(
        "-v", "--verbose", action="store_true",
        help="Print iteration count / tool count after the response",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sandcastle-sim",
        description=(
            "Smart-home sandbox for AI agents. Bring up Mosquitto + Home "
            "Assistant + a 23-device simulator + an MCP server, and either "
            "drive it from your own MCP client or use the built-in Ollama "
            "agent: sandcastle-sim 'turn off the kitchen light'."
        ),
    )
    parser.add_argument(
        "--version", action="version",
        version=_version_string(),
    )
    sub = parser.add_subparsers(dest="cmd")

    p_up = sub.add_parser("up", help="Start Mosquitto + Home Assistant (Docker).")
    _add_workdir_arg(p_up)
    p_up.set_defaults(func=cmd_up)

    p_down = sub.add_parser("down", help="Stop the Docker stack.")
    _add_workdir_arg(p_down)
    p_down.set_defaults(func=cmd_down)

    p_boot = sub.add_parser(
        "bootstrap",
        help="Onboard HA, mint long-lived token, set up MQTT (idempotent).",
    )
    _add_workdir_arg(p_boot)
    p_boot.set_defaults(func=cmd_bootstrap)

    p_sim = sub.add_parser(
        "sim", help="Run the device simulator + floor-plan GUI (foreground).",
    )
    _add_workdir_arg(p_sim)
    p_sim.set_defaults(func=cmd_sim)

    p_mcp = sub.add_parser(
        "mcp", help="Run the smart-home MCP server (foreground).",
    )
    _add_workdir_arg(p_mcp)
    p_mcp.set_defaults(func=cmd_mcp)

    p_status = sub.add_parser(
        "status", help="Show which Sandcastle ports are reachable.",
    )
    p_status.set_defaults(func=cmd_status)

    p_agent = sub.add_parser(
        "agent",
        help=(
            "Run a single prompt through the built-in Ollama + MCP agent. "
            "Same as the bare invocation: `sandcastle-sim \"prompt\"`."
        ),
    )
    p_agent.add_argument("prompt", nargs="*", help="Natural-language prompt")
    _add_agent_args(p_agent)
    p_agent.set_defaults(func=cmd_agent)

    return parser


def _version_string() -> str:
    try:
        from importlib.metadata import version
        return f"sandcastle-sim {version('sandcastle-sim')}"
    except Exception:
        from . import __version__
        return f"sandcastle-sim {__version__}"


def main(argv: Optional[List[str]] = None) -> int:
    if argv is None:
        argv = sys.argv[1:]

    # Bare-invocation shorthand: if the first arg isn't a known
    # subcommand AND it doesn't start with "-", treat the whole tail
    # as a prompt for the agent. This makes the headline use case
    # (`sandcastle-sim "turn off the kitchen light"`) work cleanly.
    parser = build_parser()
    known_cmds = {"up", "down", "bootstrap", "sim", "mcp", "status", "agent"}
    if argv and not argv[0].startswith("-") and argv[0] not in known_cmds:
        argv = ["agent", *argv]

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
