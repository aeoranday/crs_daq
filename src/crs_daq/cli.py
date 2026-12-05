"""
CLI for the CRS DAQ.

The commands supported range from high level usage to low level modifications.
"""

import json
import logging
import os
import time
from datetime import datetime
from typing import Any
from pathlib import Path

import click
import larpix
import larpix.io
from rich import print  # pylint: disable=redefined-builtin
from rich.logging import RichHandler
from rich.traceback import install

from crs_daq.base import config_loader, enforce_parallel, network_FSD_v3, pacman, utility
from crs_daq.runenv import runenv

install(show_locals=True, suppress=[click])

SUPPORTED_ASIC_VERSION: int = 3
LOG_FORMAT: str = "%(message)s"
logging.basicConfig(
    level="NOTSET",
    format=LOG_FORMAT,
    datefmt="[%X]",
    handlers=[RichHandler(rich_tracebacks=True, tracebacks_suppress=[click])],
)
log: logging.Logger = logging.getLogger(__name__)


@click.group()
def cli():
    """
    CRS DAQ CLI.
    """


@cli.group()
def configure():
    pass


@configure.command()
@click.option("--io-group", "-g", default=1, type=int, help="IO Group to network on.")
@click.option(
    "--pacman-config",
    default=Path("configs/io/pacman.json"),
    type=click.Path(readable=True, path_type=Path),
    help="Config path for the PACMAN IO.",
    show_default=True,
)
@click.option("--pacman-tile", default=-1, type=int, help="PACMAN tile to work with.")
@click.option(
    "--verbose",
    default=False,
    is_flag=True,
)
@click.option(
    "--v-cm-lvds-tx",
    default=5,
    type=int,
    help="Trim DAC for primary reference current.",
    show_default=True,
)
@click.option(
    "--tx-diff",
    default=7,
    type=int,
    help="Differential per-slice loop current DAC.",
    show_default=True,
)
@click.option(
    "--tx-slice",
    default=15,
    type=int,
    help="Slices enabled per transmitter DAC.",
    show_default=True,
)
@click.option(
    "--r-term",
    default=7,
    type=int,
    help="Receiver termination DAC.",
    show_default=True,
)
@click.option(
    "--i-rx",
    default=0,
    type=int,
    help="Receiver bias current DAC",
    show_default=True,
)
def hydra(
    io_group: int,
    pacman_config: Path,
    pacman_tile: int,
    verbose: bool,
    **kwargs,
):
    """
    Create the hydra chip network configuration JSON.
    """
    if (asic_version := runenv.config["io_group_asic_version_"][io_group]) != SUPPORTED_ASIC_VERSION:
        raise RuntimeError(
            f"Unsupported ASIC version. Got {asic_version}."
            f"Requires version {SUPPORTED_ASIC_VERSION}."
        )

    start = time.time()

    controller: larpix.Controller = larpix.Controller()
    controller.io = larpix.io.PACMAN_IO(
        config_filepath=pacman_config, relaxed=True, asic_version=SUPPORTED_ASIC_VERSION
    )
    controller.io.reset_tiles([pacman_tile], length=4096 * 4, io_group=io_group)  # 2048
    time.sleep(4096 * 4 * 1e-6)

    if verbose:
        print(f"Working on {io_group=}")

    tiles: list[int]
    if pacman_tile == -1:
        tiles = runenv.config["io_group_pacman_tile_"][io_group]
    else:
        tiles = [pacman_tile]

    kwargs.update(runenv.config)
    for tile in tiles:
        network_FSD_v3.network_larpix_tile(tile, io_group, controller, verbose, **kwargs)
    end = time.time()
    if verbose:
        print("Time elapsed: ", end - start, " s.")



@configure.command()
@click.option("--verbose", "-v", is_flag=True, default=False)
@click.option(
    "--config-path",
    type=click.Path(writable=True, path_type=Path),
    help="Path to save configuration.",
)
@click.option(
    "--controller-config",
    default=Path("configs/controller_config.json"),
    type=click.Path(readable=True, dir_okay=False, path_type=Path),
    help="Controller config specifying hydra network.",
)
@click.option(
    "--pacman-config",
    default=Path("configs/io/pacman.json"),
    type=click.Path(readable=True, dir_okay=False, path_type=Path),
    help="Config specifying PACMANs.",
)
@click.option("--pid-logged", is_flag=True, default=False)
@click.option("--update-default", is_flag=True, default=False)
def network(
    verbose: bool,
    controller_config: Path,
    pacman_config: Path,
    config_path: Path | None,
    pid_logged: bool,
    update_default: bool,
):
    """
    Network the LArPix chips from the given controller and PACMAN configurations.
    """
    with open(pacman_config, "r", encoding="utf-8") as f:
        pacman_configs: dict[str, Any] = json.load(f)

    with open(controller_config, "r", encoding="utf-8") as f:
        controller_configs: dict[str, Any] = json.load(f)

    controller: larpix.Controller = larpix.Controller()
    controller.io = larpix.io.PACMAN_IO(relaxed=True, config_filepath=pacman_config, asic_version=3)

    # for each io_group, perform networking
    all_network_keys: list[list[larpix.Key]] = []
    for io_group, _ in pacman_configs["io_group"]:
        default_config, new_network_keys = network_FSD_v3.network_by_io_group(
            io_group, controller_configs[str(io_group)], config_path, update_default, verbose, **runenv.config
        )
        all_network_keys += new_network_keys
        config_loader.load_config_from_directory(controller, default_config)
        pacman.enable_pacman_uart_from_io_channel(
            controller.io, io_group, list({chip.io_channel for chip in controller.chips})
        )

    log.info("starting networking: io_groups=%s", pacman_configs["io_group"])
    pos: int = 0

    tag = "networking..."
    if pid_logged:
        pid: int = os.getpid()
        tag = utility.get_from_process_log(pid)
        pos = enforce_parallel.tag_to_config_map[tag]

    ok, diff, _ = enforce_parallel.enforce_iterative(
        controller, all_network_keys, controller_configs, pbar_desc=tag, pbar_position=pos
    )
    if not ok:
        raise RuntimeError("Unconfigured chips!", diff)

    if pid_logged:
        print(f"\n{tag} networked successfully")

    log.info("completed networking: io_groups=%s", pacman_configs["io_group"])


@configure.command("larpix")
@click.option(
    "--asic-config-dir",
    type=click.Path(readable=True, file_okay=False, dir_okay=True, path_type=Path),
    help="ASIC config directory to load from and enforce.",
)
@click.option(
    "--config-subdir",
    type=click.Path(readable=True, file_okay=False, dir_okay=True, path_type=Path),
    help="Subdirectory in larger config dir. Ignored if asic-config is not specified.",
)
@click.option(
    "--pacman-config",
    type=click.Path(readable=True, dir_okay=False, path_type=Path),
    default=Path("configs/io/pacman.json"),
    help="Config specifying PACMANs.",
)
@click.option(
    "--asic-version",
    type=click.Choice(["lightpix-1", 2, "2b", "2d", 3]),
    default=3,
    help="ASIC version to use.",
)
@click.option("--pid-logged", is_flag=True, default=False)
@click.option("--no-unmask-last", is_flag=True, default=False)
def configure_larpix(**kwargs) -> None:
    """
    Configure a LArPix Controller with the given configurations.
    """
    with open(kwargs["pacman_config"], "r", encoding="utf-8") as f:
        pacman_configs: dict[str, Any] = json.load(f)

    controller: larpix.Controller = larpix.Controller()
    controller.io = larpix.io.PACMAN_IO(
        relaxed=True,
        config_filepath=kwargs["pacman_config"],
        asic_version=kwargs["asic_version"],
    )

    # list of network keys in order from root chip, for parallel configuration enforcement
    all_network_keys: list[list[larpix.Key]] = []
    for io_group, _ in pacman_configs["io_group"]:
        all_network_keys += utility.get_io_group_keys(
            io_group, runenv.config["network_config_paths_file_"]
        )
        io_group_config: Path = utility.get_io_group_config_path(
            io_group, kwargs["asic_config_dir"], kwargs["config_subdir"], runenv.config["asic_config_paths_file_"]
        )
        _ = config_loader.load_config_from_directory(controller, io_group_config)

        # ensure UARTs are enable on pacman to receive configuration packets
        pacman.enable_pacman_uart_from_io_channel(
            controller.io,
            io_group,
            list({chip.io_channel for chip in controller.chips}),
        )

    pos: int = 0
    tag: str = "configuring..."
    if kwargs["pid_logged"]:
        pid: int = os.getpid()
        tag = utility.get_from_process_log(pid)
        if tag is None:
            raise RuntimeError(f"Could not find the PID = {pid} in the log file.")
        pos = enforce_parallel.tag_to_config_map[tag]

    log.info(
        "started configuring: io_groups=%s, %s/%s",
        pacman_configs["io_group"],
        kwargs["asic_config_dir"],
        kwargs["config_subdir"],
    )
    # enforce all configurations in parallel (one chip per io channel per cycle)
    ok, diff, _ = enforce_parallel.enforce_parallel(
        controller,
        all_network_keys,
        unmask_last=not kwargs["no_unmask_last"],
        pbar_desc=tag,
        pbar_position=pos,
    )
    if not ok:
        raise RuntimeError(diff)

    if kwargs["pid_logged"]:
        print(f"\n{tag} configured successfully")
    log.info("completed configuring: io_groups=%s", pacman_configs["io_group"])


@cli.command()
@click.option("--verbose", "-v", is_flag=True, default=False)
@click.option("--off", is_flag=True, default=False, help="Power off PACMAN to LArPix.")
@click.option(
    "--pacman-config",
    default=Path("configs/io/pacman.json"),
    type=click.Path(readable=True, dir_okay=False, path_type=Path),
    help="Config specifying PACMANs.",
    show_default=True,
)
@click.option(
    "--asic-version",
    type=click.Choice(["lightpix-1", 2, "2b", "2d", 3]),
    default=3,
    help="ASIC version to use.",
)
@click.option(
    "--reset-cycles",
    type=int,
    default=4096,
    help="Number of clock cycles to wait before hard reset.",
)
def power(verbose: bool, off: bool, pacman_config: Path, asic_version: int, reset_cycles: int) -> None:
    """
    Configure PACMANs using the given configuration.
    """
    pacman_configs: dict[str, Any] = {}
    with open(pacman_config, "r", encoding="utf-8") as f:
        pacman_configs = json.load(f)

    controller: larpix.Controller = larpix.Controller()
    controller.io = larpix.io.PACMAN_IO(
        relaxed=True, config_filepath=pacman_config, asic_version=asic_version
    )

    # for each io_group, perform networking
    log.info("starting power up")

    runenv.config["reset_cycles"] = reset_cycles

    for io_group_ip_pair in pacman_configs["io_group"]:
        io_group: int = io_group_ip_pair[0]
        print(f"Powering {'off' if off else ''} IO Group {io_group}")

        if off:
            controller.io.set_reg(0x00000010, 0, io_group=io_group)
            controller.io.set_reg(0x00000014, 0, io_group=io_group)
            utility.update_json(runenv.config["asic_config_paths_file_"], io_group, None)
            utility.update_json(runenv.config["network_config_paths_file_"], io_group, None)
            continue

        pacman.configure_io_group(controller, io_group, verbose, **runenv.config)

    log.info("Powered %s.", 'off' if off else 'on')


@cli.command()
def record():
    """
    Start data recording on the CRS DAQ.
    """
    pass


@cli.command()
@click.option("--verbose", "-v", is_flag=True, default=False)
@click.option(
    "--pacman-config",
    "-p",
    default=Path("configs/io/pacman.json"),
    type=click.Path(readable=True, dir_okay=False, path_type=Path),
    show_default=True,
    help="Config specifying PACMANs.",
)
@click.option(
    "--asic-version",
    type=click.Choice(["lightpix-1", 2, "2b", "2d", 3]),
    default=3,
    help="ASIC version to use.",
)
@click.option(
    "--io-group",
    "-g",
    type=int,
    default=1,
    help="The IO Group number to monitor.",
    show_default=True,
)
def monitor(**kwargs) -> None:
    """
    Monitor the power on an IO group.
    """
    with open(kwargs["pacman_config"], "r", encoding="utf-8") as f:
        pacman_configs: dict[str, Any] = json.load(f)

    controller: larpix.Controller = larpix.Controller()
    controller.io: larpix.io.PACMAN_IO = larpix.io.PACMAN_IO(
        relaxed=True,
        config_filepath=kwargs["pacman_config"],
        asic_version=kwargs["asic_version"],
    )

    if kwargs["verbose"]:
        print(f"Using config path {pacman_configs!s}")

    print("Press Ctrl-C to exit.")
    while True:
        print()
        print(datetime.now())
        print(f"Looking at IO Group {kwargs['io_group']}")

        _ = pacman.power_readback(
            controller.io, kwargs["io_group"], "v1rev5", range(1, 11)
        )
        time.sleep(10)


@cli.command()
@click.option(
    "--show",
    is_flag=True,
    default=False,
    help="Show the shell completion installation commands.",
)
@click.option(
    "--install",
    is_flag=True,
    default=False,
    help="Install the shell completions for `crs_daq`.",
)
def shell_completions(show: bool, install: bool) -> None:
    """
    Generate the shell completion commands.

    Without any flags, the command defaults to showing what the completion command will be. Only
    bash, zsh, and fish are supported shells.
    """
    if not (show or install):
        show = True

    home_config: Path = Path("~/.config/").expanduser()
    crs_daq_config: Path
    if home_config.is_dir():
        crs_daq_config = home_config / "crs_daq"
    else:
        crs_daq_config = Path("~/.crs_daq").expanduser()

    mkdir_command: str = f"mkdir {crs_daq_config!s}"
    completions_command: str
    main_command: str
    shell: str
    match os.environ["SHELL"].split("/")[-1]:
        case "bash":
            shell = "bash"
            completion_path: Path = crs_daq_config / "crs_daq-complete.bash"
            main_command: str = "_CRS_DAQ_COMPLETE=bash_source crs_daq"
            completions_command = (
                mkdir_command
                + " && "
                + main_command
                + f" > {completion_path!s}"
                + " && "
                + f"echo 'source {completion_path!s}' >> ~/.bashrc"
            )
        case "zsh":
            shell = "zsh"
            completion_path: Path = crs_daq_config / "crs_daq-complete.zsh"
            main_command = "_CRS_DAQ_COMPLETE=bash_source crs_daq"
            completions_command = (
                mkdir_command
                + " && "
                + main_command
                + f" > {completion_path!s}"
                + " && "
                + f"echo 'source {completion_path!s}' >> ~/.zshrc"
            )
        case "fish":
            shell = "fish"
            completion_path: Path = Path(
                "~/.config/fish/completions/crs_daq.fish"
            ).expanduser()
            main_command = "_CRS_DAQ_COMPLETE=fish_source crs_daq"
            completions_command = main_command + f" > {completion_path!s}"
    if show:
        print("\n" + completions_command + "\n")
        print(f"Contents of _CRS_DAQ_COMPLETE={shell}_source crs_daq:\n")
        os.system(main_command)
    if install:
        os.system(completions_command)


if __name__ == "__main__":
    cli()
