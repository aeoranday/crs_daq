"""
CLI for the CRS DAQ.

The commands supported range from high level usage to low level modifications.
"""

import json
import os
import os
from datetime import datetime

from pathlib import Path

import click
from rich import print
from rich.progress import track
import larpix
import larpix.io

from crs_daq.base import config_loader, pacman, utility
from crs_daq.runenv import runenv


@click.group()
def cli():
    """
    CRS DAQ CLI.
    """


@cli.command()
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
@click.option("--pid-logged", is_flag=True, default=False)
@click.option("--no-unmask-last", is_flag=True, default=False)
@click.option(
    "--asic-version",
    type=click.Choice(["lightpix-1", 2, "2b", "2d", 3]),
    default=3,
    help="ASIC version to use.",
)
def power(**kwargs) -> None:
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
            io_group, kwargs["asic_config_dir"], kwargs["config_subdir"]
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
    if pid_logged:
        pid: int = os.getpid()
        tag = utility.get_from_process_log(pid)
        if tag is None:
            raise RuntimeError(f"Could not find the PID = {pid} in the log file.")
        pos = enforce_parallel.tag_to_config_map[tag]

    logger.info(
        "started configuring: io_groups=%s, %s/%s",
        pacman_configs["io_group"],
        kwargs["asic_config_dir"],
        kwargs["config_subdir"],
    )
    # enforce all configurations in parallel (one chip per io channel per cycle)
    ok, diff, _ = enforce_parallel.enforce_parallel(
        controller,
        all_network_keys,
        unmask_last=not no_unmask_last,
        pbar_desc=tag,
        pbar_position=pos,
    )
    if not ok:
        raise RuntimeError(diff)

    if pid_logged:
        print(f"\n{tag} configured successfully")
    logger.info("completed configuring: io_groups=%s", pacman_configs["io_group"])


@cli.command()
def configure():
    pass


@cli.command()
def record():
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
                + main_command + f" > {completion_path!s}"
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
                + main_command + f" > {completion_path!s}"
                + " && "
                + f"echo 'source {completion_path!s}' >> ~/.zshrc"
            )
        case "fish":
            shell = "fish"
            completion_path: Path = Path("~/.config/fish/completions/crs_daq.fish").expanduser()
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
