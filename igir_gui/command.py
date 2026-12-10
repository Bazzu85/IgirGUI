"""Typed configuration and safe command construction for the Igir CLI."""

from __future__ import annotations

import os
import shlex
import subprocess
from dataclasses import dataclass, field
from typing import Literal


CommandName = Literal[
    "copy", "move", "link", "extract", "zip", "playlist", "test",
    "report", "fixdat", "clean",
]


@dataclass(slots=True)
class IgirConfig:
    executable: str = ""
    commands: list[CommandName] = field(default_factory=lambda: ["copy"])
    inputs: list[str] = field(default_factory=list)
    dats: list[str] = field(default_factory=list)
    output: str = ""
    report_output: str = ""
    fixdat_output: str = ""
    link_mode: Literal["hardlink", "symlink", "reflink"] = "hardlink"
    dir_mirror: bool = False
    dir_dat_name: bool = False
    dir_dat_description: bool = False
    dir_letter: bool = False
    dir_game_subdir: Literal["never", "multiple", "always"] = "multiple"
    single: bool = False
    prefer_region: str = ""
    prefer_language: str = ""
    filter_region: str = ""
    filter_language: str = ""
    prefer_revision: Literal["", "older", "newer"] = ""
    prefer_verified: bool = False
    prefer_good: bool = False
    prefer_retail: bool = False
    only_retail: bool = False
    filter_regex: list[str] = field(default_factory=list)
    filter_regex_exclude: list[str] = field(default_factory=list)
    no_demo: bool = False
    no_beta: bool = False
    no_sample: bool = False
    no_prototype: bool = False
    no_unlicensed: bool = False
    no_bad: bool = False
    no_unverified: bool = False
    merge_roms: Literal["", "fullnonmerged", "nonmerged", "split", "merged"] = ""
    merge_discs: bool = False
    exclude_disks: bool = False
    patch_inputs: list[str] = field(default_factory=list)
    patch_only: bool = False
    playlist_mode: Literal["multiple", "always"] = "multiple"
    playlist_extensions: str = ""
    header: str = ""
    remove_headers: str = ""
    overwrite: bool = False
    overwrite_invalid: bool = False
    clean_dry_run: bool = False
    symlink_relative: bool = False
    verbose: int = 0


@dataclass(slots=True)
class CommandResult:
    argv: list[str]
    display: str
    warnings: list[str]


def _append_values(args: list[str], option: str, values: list[str]) -> None:
    for value in values:
        normalized = value.strip()
        if normalized:
            args.extend((option, normalized))


def _append_option(args: list[str], option: str, value: str) -> None:
    normalized = value.strip()
    if normalized:
        args.extend((option, normalized))


def build_command(config: IgirConfig, *, dry_run: bool = False) -> CommandResult:
    """Build the exact process argv; dry-run is a UI preview, not an Igir flag."""
    warnings: list[str] = []
    commands = list(dict.fromkeys(config.commands))
    if not commands:
        raise ValueError("Seleziona almeno un comando Igir.")
    if not config.inputs and "clean" not in commands:
        raise ValueError("Aggiungi almeno un percorso ROM in input.")
    if any(command in commands for command in ("copy", "move", "link", "clean")) and not config.output.strip():
        raise ValueError("Il comando selezionato richiede una cartella di output.")
    if any(command in commands for command in ("extract", "zip")) and not any(
        command in commands for command in ("copy", "move")
    ):
        raise ValueError("extract e zip richiedono anche il comando copy o move.")
    if any(command in commands for command in ("report", "fixdat")) and not config.dats:
        raise ValueError("Report e fixdat richiedono almeno un file o percorso DAT.")
    if config.single and not config.dats:
        raise ValueError("L'opzione 1G1R (--single) richiede almeno un DAT.")
    if (config.prefer_region or config.prefer_language or config.prefer_revision) and not config.single:
        warnings.append("Le preferenze 1G1R sono applicate da Igir solo con --single.")
    if config.patch_only and not config.patch_inputs:
        raise ValueError("--patch-only richiede almeno un percorso patch.")
    if "move" in commands:
        warnings.append("move sposta i ROM di origine: verifica input e destinazione prima di continuare.")
    if "clean" in commands and not config.clean_dry_run:
        warnings.append("clean può rimuovere file dall'output: verifica la destinazione.")
    if config.overwrite or config.overwrite_invalid:
        warnings.append("Le opzioni di sovrascrittura possono sostituire file esistenti.")
    if dry_run:
        warnings.append("Anteprima: il comando non è stato eseguito.")

    if config.executable.strip():
        argv = [config.executable.strip()]
    else:
        argv = ["npx", "igir@latest"]
    argv.extend(commands)

    _append_values(argv, "--input", config.inputs)
    _append_values(argv, "--dat", config.dats)
    _append_values(argv, "--patch", config.patch_inputs)
    _append_option(argv, "--output", config.output)
    _append_option(argv, "--report-output", config.report_output if "report" in commands else "")
    _append_option(argv, "--fixdat-output", config.fixdat_output if "fixdat" in commands else "")
    if "link" in commands:
        argv.extend(("--link-mode", config.link_mode))
        if config.symlink_relative:
            argv.append("--symlink-relative")

    for enabled, option in (
        (config.dir_mirror, "--dir-mirror"),
        (config.dir_dat_name, "--dir-dat-name"),
        (config.dir_dat_description, "--dir-dat-description"),
        (config.dir_letter, "--dir-letter"),
        (config.merge_discs, "--merge-discs"),
        (config.exclude_disks, "--exclude-disks"),
        (config.patch_only, "--patch-only"),
        (config.only_retail, "--only-retail"),
        (config.prefer_verified, "--prefer-verified"),
        (config.prefer_good, "--prefer-good"),
        (config.prefer_retail, "--prefer-retail"),
        (config.overwrite, "--overwrite"),
        (config.overwrite_invalid, "--overwrite-invalid"),
        (config.clean_dry_run and "clean" in commands, "--clean-dry-run"),
        (config.no_demo, "--no-demo"),
        (config.no_beta, "--no-beta"),
        (config.no_sample, "--no-sample"),
        (config.no_prototype, "--no-prototype"),
        (config.no_unlicensed, "--no-unlicensed"),
        (config.no_bad, "--no-bad"),
        (config.no_unverified, "--no-unverified"),
    ):
        if enabled:
            argv.append(option)

    if config.dir_game_subdir != "multiple":
        argv.extend(("--dir-game-subdir", config.dir_game_subdir))
    if config.single:
        argv.append("--single")
        _append_option(argv, "--prefer-region", config.prefer_region)
        _append_option(argv, "--prefer-language", config.prefer_language)
        _append_option(argv, "--prefer-revision", config.prefer_revision)
    _append_option(argv, "--filter-region", config.filter_region)
    _append_option(argv, "--filter-language", config.filter_language)
    _append_values(argv, "--filter-regex", config.filter_regex)
    _append_values(argv, "--filter-regex-exclude", config.filter_regex_exclude)
    if config.merge_roms:
        argv.extend(("--merge-roms", config.merge_roms))
    if config.playlist_mode != "multiple":
        argv.extend(("--playlist-mode", config.playlist_mode))
    _append_option(argv, "--playlist-extensions", config.playlist_extensions)
    _append_option(argv, "--header", config.header)
    _append_option(argv, "--remove-headers", config.remove_headers)
    if config.verbose:
        argv.append("-" + "v" * min(max(config.verbose, 1), 3))

    display = subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)
    return CommandResult(argv=argv, display=display, warnings=warnings)
