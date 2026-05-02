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


def cmd_start(args: argparse.Namespace) -> int:
    """One-shot bring-up: docker stack + bootstrap + sim + MCP.

    The headline first-run flow. After this returns the user can:
      * open http://localhost:8766 to see the floor plan
      * click on devices to fiddle manually
      * run ``sandcastle-sim "your prompt"`` once they've also
        got Ollama serving a tool-use model

    Idempotent — already-running components are skipped, prior
    bootstrap is detected, sim and MCP that are already up stay up.
    """
    from . import runtime

    workdir = _resolve_workdir(args.workdir)
    if not _running_in_repo_checkout():
        print(f"Workdir: {workdir}")
        _ensure_workdir(workdir)

    # 1. Docker stack (Mosquitto + HA).
    print("Starting Sandcastle Sim ...", flush=True)
    print("  [1/4] Mosquitto + Home Assistant (Docker)", flush=True)
    rc = subprocess.call(
        ["docker", "compose", "up", "-d"],
        cwd=str(workdir),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL if args.quiet else None,
    )
    if rc != 0:
        print("  Docker compose up failed — is the daemon running?", file=sys.stderr)
        return rc

    # 2. Wait for HA to come online (slow first boot is normal).
    print("  [2/4] waiting for Home Assistant ...", end="", flush=True)
    if not runtime.wait_for_http("http://localhost:8123/manifest.json", timeout=180):
        print(" timeout")
        print(
            "  HA didn't respond in 180s. Check `sandcastle-sim logs ha` or "
            "`docker compose logs homeassistant`.", file=sys.stderr,
        )
        return 1
    print(" ready", flush=True)

    # 3. Bootstrap if needed (idempotent — script self-detects).
    print("  [3/4] bootstrap (HA onboarding, areas, MQTT integration)", flush=True)
    rc = _run_bootstrap(workdir, quiet=True)
    if rc != 0:
        print("  Bootstrap failed; rerun with `sandcastle-sim bootstrap` to debug.",
              file=sys.stderr)
        return rc

    # 4. Spawn simulator + MCP server in the background.
    print("  [4/4] starting simulator + MCP server (background)", flush=True)
    env = _env_with_dotenv(workdir)
    for comp in runtime.COMPONENTS:
        existing = runtime.status_component(workdir, comp)
        if existing:
            print(f"        • {comp.label}: already running (PID {existing})")
            continue
        pid = runtime.start_component(workdir, comp, env)
        # Wait briefly for the port to come up so we can report
        # "ready" rather than just "started" — first-run module
        # imports on the simulator + MCP server are quick (~1 s).
        ok = runtime.wait_for_port("127.0.0.1", comp.port, timeout=15)
        marker = "ready" if ok else "starting (still loading)"
        print(f"        • {comp.label}: {marker} on :{comp.port} (PID {pid})")

    # 5. Print success message + next-step hints.
    print()
    print("Sandcastle Sim is up.")
    print()
    print("  Floor plan:   http://localhost:8766")
    print("  Click any device to control it manually.")
    print()
    print("Drive it with natural language (requires Ollama running):")
    print("  sandcastle-sim \"turn off the kitchen counter light\"")
    print("  sandcastle-sim \"set up movie night\"")
    print("  sandcastle-sim \"what happened in the home recently?\"")
    print()
    print("Other commands:")
    print("  sandcastle-sim status   — show what's running")
    print("  sandcastle-sim logs     — tail simulator + MCP logs")
    print("  sandcastle-sim stop     — bring everything down")
    return 0


def cmd_stop(args: argparse.Namespace) -> int:
    """Gracefully stop sim + MCP, then bring the Docker stack down.

    Each Sandcastle-managed background process gets SIGTERM and up
    to 10 s to shut down cleanly. If a process refuses to exit
    we escalate to SIGKILL and report that to the user. Docker
    Compose handles its own graceful shutdown of Mosquitto + HA
    (10 s grace before SIGKILL by default).
    """
    from . import runtime

    workdir = _resolve_workdir(args.workdir)
    print("Stopping Sandcastle Sim ...", flush=True)
    for comp in runtime.COMPONENTS:
        pid = runtime.status_component(workdir, comp)
        if pid is None:
            print(f"  • {comp.label}: not running")
            continue
        print(f"  • {comp.label}: SIGTERM -> PID {pid}", end="", flush=True)
        result = runtime.stop_component(
            workdir, comp, timeout=10.0, progress=True,
        )
        if result == "stopped":
            print(" stopped")
        elif result == "killed":
            print(" KILLED (didn't respond to SIGTERM)")
        else:
            print(f" {result}")

    if args.keep_docker:
        print("  • Mosquitto + Home Assistant: kept (--keep-docker)")
        return 0

    print("  • Mosquitto + Home Assistant: docker compose down ...",
          end="", flush=True)
    rc = subprocess.call(
        ["docker", "compose", "down"],
        cwd=str(workdir),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL if args.quiet else None,
    )
    if rc != 0:
        print(" failed")
        return rc
    print(" stopped")
    return 0


def cmd_logs(args: argparse.Namespace) -> int:
    """Tail the background components' log files."""
    from . import runtime

    workdir = _resolve_workdir(args.workdir)
    if args.component == "all":
        names = [c.name for c in runtime.COMPONENTS]
    elif args.component in {"ha", "homeassistant", "mosquitto", "docker"}:
        # Special case: tail Docker container logs instead.
        cmd = ["docker", "compose", "logs", "-f", "--tail=200"]
        if args.component in ("ha", "homeassistant"):
            cmd.append("homeassistant")
        elif args.component == "mosquitto":
            cmd.append("mosquitto")
        try:
            return subprocess.call(cmd, cwd=str(workdir))
        except KeyboardInterrupt:
            return 0
    else:
        names = [args.component]
    return runtime.tail_logs(workdir, names, follow=not args.no_follow, lines=args.lines)


def _run_bootstrap(workdir: Path, quiet: bool = False) -> int:
    """Run the HA bootstrap script in-process. Idempotent."""
    repo_script = Path.cwd() / "scripts" / "bootstrap_ha.py"
    if repo_script.is_file():
        kwargs = {"cwd": str(workdir)}
        if quiet:
            kwargs["stdout"] = subprocess.DEVNULL
        return subprocess.call(
            [sys.executable, str(repo_script)], **kwargs,
        )
    print(
        "  warning: bootstrap_ha.py not found at scripts/bootstrap_ha.py. "
        "If you installed via pip, re-run from a workdir with the script "
        "available, or run bootstrap manually.",
        file=sys.stderr,
    )
    return 0  # don't fail start if bootstrap script is missing


def _env_with_dotenv(workdir: Path) -> dict:
    """Return a copy of the environment with workdir/.env overlaid."""
    env = os.environ.copy()
    env_path = workdir / ".env"
    if env_path.is_file():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


def cmd_status(args: argparse.Namespace) -> int:
    """Print port reachability + background-process PIDs."""
    from . import runtime

    workdir = _resolve_workdir(getattr(args, "workdir", None))
    checks = [
        ("Mosquitto",      1883, None),
        ("Home Assistant", 8123, None),
        ("MCP server",     8765, "mcp"),
        ("Simulator+GUI",  8766, "sim"),
        ("Ollama",         11434, None),
    ]
    print("Sandcastle Sim — status")
    print("-" * 56)
    comps_by_name = {c.name: c for c in runtime.COMPONENTS}
    for label, port, comp_name in checks:
        on = _port_open(port)
        marker = "UP  " if on else "DOWN"
        suffix = ""
        if comp_name:
            comp = comps_by_name.get(comp_name)
            if comp:
                pid = runtime.status_component(workdir, comp)
                if pid:
                    suffix = f"  (PID {pid}, sandcastle-managed)"
                elif on:
                    suffix = "  (foreground or external)"
        print(f"  [{marker}] {label:18}  127.0.0.1:{port}{suffix}")
    print()
    print(f"Workdir: {workdir}")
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

    # The headline command. Bundles the entire bring-up so first-run
    # users don't juggle four separate commands.
    p_start = sub.add_parser(
        "start",
        help=(
            "One-shot: bring up Docker + bootstrap HA + spawn the "
            "simulator and MCP server in the background. Open the "
            "floor plan in a browser when it returns."
        ),
    )
    _add_workdir_arg(p_start)
    p_start.add_argument(
        "-q", "--quiet", action="store_true",
        help="Suppress docker / bootstrap progress output",
    )
    p_start.set_defaults(func=cmd_start)

    p_stop = sub.add_parser(
        "stop",
        help="Stop the simulator + MCP, then bring the Docker stack down.",
    )
    _add_workdir_arg(p_stop)
    p_stop.add_argument(
        "--keep-docker", action="store_true",
        help="Stop simulator + MCP only; leave Mosquitto + HA running.",
    )
    p_stop.add_argument(
        "-q", "--quiet", action="store_true",
        help="Suppress docker compose down output",
    )
    p_stop.set_defaults(func=cmd_stop)

    p_logs = sub.add_parser(
        "logs",
        help=(
            "Tail logs. `sandcastle-sim logs sim` / `mcp` / `all` for the "
            "background processes; `ha` / `mosquitto` / `docker` for "
            "container logs."
        ),
    )
    _add_workdir_arg(p_logs)
    p_logs.add_argument(
        "component", nargs="?", default="all",
        help="sim | mcp | all | ha | mosquitto | docker (default: all)",
    )
    p_logs.add_argument("--no-follow", action="store_true")
    p_logs.add_argument("--lines", type=int, default=50)
    p_logs.set_defaults(func=cmd_logs)

    p_up = sub.add_parser(
        "up",
        help="Start Mosquitto + Home Assistant only. Use `start` for the full bring-up.",
    )
    _add_workdir_arg(p_up)
    p_up.set_defaults(func=cmd_up)

    p_down = sub.add_parser(
        "down",
        help="Stop the Docker stack only. Use `stop` for the full tear-down.",
    )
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
    known_cmds = {
        "start", "stop", "logs",
        "up", "down", "bootstrap", "sim", "mcp", "status", "agent",
    }
    if argv and not argv[0].startswith("-") and argv[0] not in known_cmds:
        argv = ["agent", *argv]

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
