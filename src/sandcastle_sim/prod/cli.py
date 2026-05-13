"""Argparse subtree for the ``prod`` top-level subcommand.

The shape::

    sandcastle-sim prod <subcommand> [options]

For now only ``onboard`` is implemented — other prod commands
(``status``, ``dev``, ``lock``, ``token rotate``, ``allowlist edit``,
``audit``, ``refresh``, ``kill``, ``verify``) come in subsequent
iterations. They share the same dispatch surface so adding them is
local to this file plus the matching command module.

This module is intentionally light: ``register`` adds nodes to an
existing argparse parser provided by the top-level ``cli.py``, and
``dispatch`` runs the chosen command. cli.py gains ~30 lines to
hand off; the prod surface lives here.
"""

from __future__ import annotations

import argparse
from typing import Callable, Dict

from . import onboard


def register(parent_subparsers: "argparse._SubParsersAction") -> None:
    """Add the ``prod`` subtree to the top-level subparsers."""
    prod_parser = parent_subparsers.add_parser(
        "prod",
        help="Connect sandcastle-sim to your real Home Assistant.",
        description=(
            "The 'prod' subcommands target your existing Home Assistant "
            "install (REST + WebSocket). See docs/prod-profile-design.md "
            "and docs/security.md for the full design and threat model."
        ),
    )
    sub = prod_parser.add_subparsers(dest="prod_command", required=True)

    # ----- onboard
    p_onboard = sub.add_parser(
        "onboard",
        help="Interactive wizard: connect to an existing HA install.",
    )
    p_onboard.add_argument(
        "--label",
        help="Profile label (default: prompts for one). "
             "Must match ^[a-z][a-z0-9_-]{0,31}$.",
    )
    p_onboard.add_argument(
        "--reonboard",
        action="store_true",
        help="Re-run wizard over an existing profile. "
             "Preserves prod-allowlist.yaml and audit.log; replaces .env, "
             "profile.yaml, state.json.",
    )
    p_onboard.add_argument(
        "--insecure",
        action="store_true",
        help="Skip TLS certificate verification (self-signed HA on LAN). "
             "Persisted in profile.yaml; every command will print a warning.",
    )
    p_onboard.set_defaults(func=cmd_onboard)


# --------------------------------------------------------------- command handlers


def cmd_onboard(args: argparse.Namespace) -> int:
    opts = onboard.OnboardOptions(
        label_arg=getattr(args, "label", None),
        reonboard=getattr(args, "reonboard", False),
        insecure=getattr(args, "insecure", False),
    )
    rc = onboard.run_onboard(onboard.TerminalConsole(), opts)
    if rc == 0:
        _mirror_real_preset(getattr(args, "label", None))
    return rc


def _mirror_real_preset(label_arg) -> None:
    """Write workdir/.env.real from the newly-onboarded profile.

    `prod onboard` writes the profile to `~/.sandcastle/<label>/.env`,
    but `sandcastle-sim prod-live` reads from a workdir-local
    `.env.real` preset. Without this hook, a successful onboard leaves
    prod-live unable to find its preset. Resolves the workdir the same
    way the top-level CLI does so users running from a checkout vs. a
    pip-install land in the right place.
    """
    from pathlib import Path
    from .. import paths as legacy_paths  # noqa: F401  (kept for symmetry)
    from . import paths
    from ..cli import _resolve_workdir

    # `prod onboard` doesn't accept --workdir, so use the same default
    # resolution as the rest of the CLI (cwd if it looks like a repo,
    # else ~/.local/share/sandcastle-sim).
    workdir = _resolve_workdir(None)

    # Find which profile was just written. If the user passed --label,
    # use it; otherwise fall back to the latest-mtime profile dir.
    if label_arg:
        profile_env = paths.env_path(label_arg)
    else:
        profile_root = Path.home() / ".sandcastle"
        if not profile_root.is_dir():
            return
        envs = sorted(
            profile_root.glob("*/.env"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if not envs:
            return
        profile_env = envs[0]

    if not profile_env.is_file():
        return
    dst = workdir / ".env.real"
    header = (
        f"# Auto-mirrored from {profile_env} on `prod onboard`. The real-HA\n"
        f"# preset that `sandcastle-sim prod-live` reads. Regenerated on every\n"
        f"# `prod onboard` (including --reonboard) so a rotated token stays\n"
        f"# in sync. Edit the source under ~/.sandcastle/<label>/.env, not\n"
        f"# this file.\n"
    )
    dst.write_text(header + profile_env.read_text() + "\n")
    dst.chmod(0o600)
    print(f"  Mirrored to {dst} (used by `sandcastle-sim prod-live`).")


# --------------------------------------------------------------- dispatch


_COMMANDS: Dict[str, Callable[[argparse.Namespace], int]] = {
    "onboard": cmd_onboard,
}


def dispatch(args: argparse.Namespace) -> int:
    """Run the chosen prod subcommand. Called by top-level ``cli.py``."""
    if not getattr(args, "prod_command", None):
        # argparse should've enforced required=True; defensive.
        raise SystemExit("no prod subcommand given")
    fn = _COMMANDS.get(args.prod_command)
    if fn is None:
        raise SystemExit(f"unknown prod subcommand: {args.prod_command}")
    return fn(args)
