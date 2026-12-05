import json
import time
from pathlib import Path
from typing import Any

import larpix
import numpy as np

from crs_daq.base import asic, config_loader, pacman, uart, utility
from crs_daq.utils import datetime_now

ASIC_VERSION: int = 3
V3_10X16_ROOT_IDS: list[int] = [151, 111, 61, 21]
i_tx_diff = 7
tx_slices = 15
r_term = 7
i_rx = 3
v_cm_lvds_tx = 5

_default_clk_ctrl = 0

clk_ctrl_2_clk_ratio_map = {0: 10, 1: 20, 2: 40, 3: 80}


def get_io_group_io_channel_to_chips_map(
    network_config: str,
    tiles: list[int] | None = None,
    keys_to_use: list[larpix.Key] | None = None,
) -> dict[tuple[int, int], list[larpix.Key]]:
    """
    Get the mapping from (<IO Group>, <IO Channel>) to LArPix chip Key.

    Parameters
    ----------
    network_config : str
        The network configuration path to be loaded and parsed for connections.
    tiles : list[int] | None, default: None
        When given, used to check that an IO channel number is within the list of tiles.
    keys_to_use : list[larpix.Key] | None, default: None
        When given, used as a list of Keys that are to be used. All other keys for the same
        (IO group, IO channel) are not considered.

    Returns
    -------
    dict[tuple[int, int], list[larpix.Key]]
        Each element has all chip Keys that belong to the same IO group and IO channel.
    """
    controller: larpix.Controller = larpix.Controller()
    controller.load(network_config)

    iog_ioc_to_keys: dict[tuple[int, int], list[larpix.Key]] = {}
    for io_group, io_channels in controller.network.items():
        for io_channel in io_channels:
            if tiles is not None and utility.io_channel_to_tile(io_channel) not in tiles:
                continue
            network_keys: list[larpix.Key] = controller.get_network_keys(
                io_group, io_channel, root_first_traversal=True
            )

            # Use all of the network keys.
            if keys_to_use is None:
                iog_ioc_to_keys[(io_group, io_channel)] = network_keys
                continue

            # Use our selection of keys
            iog_ioc_to_keys[(io_group, io_channel)] = [
                key for key in keys_to_use if key in network_keys
            ]

    return iog_ioc_to_keys


def network_ext_node(
    controller: larpix.Controller, io_group: int, io_channel: int, chip_id: int
) -> None:
    """
    Create an 'ext' node on the controller's network.

    Parameters
    ----------
    controller : larpix.Controller
        The Controller who's network is to be modified.
    io_group : int
        The IO group number of the chip to mark as 'ext'.
    io_channel : int
        The IO channel number of the chip to mark as 'ext'.
    chip_id : int
        The chip ID number of the chip to mark as 'ext'.
    """
    controller.add_network_node(io_group, io_channel, controller.network_names, "ext", root=True)
    controller.add_network_link(io_group, io_channel, "miso_us", ("ext", chip_id), 0)
    controller.add_network_link(io_group, io_channel, "miso_ds", (chip_id, "ext"), 0)
    controller.add_network_link(io_group, io_channel, "mosi", ("ext", chip_id), 0)
    return


def network_ext_node_from_tuple(
    controller: larpix.Controller, iog_ioc_cid: tuple[int, int, int]
) -> None:
    """
    Create an 'ext' node on the controller's network.

    Parameters
    ----------
    controller : larpix.Controller
        The Controller who's network is to be modified.
    iog_ioc_cid : tuple[int, int, int]
        The IO Group number, IO channel number, and chip ID number as a 3-tuple.

    See Also
    --------
    crs_daq.base.network_FSD_v3.network_ext_node
    """
    network_ext_node(controller, *iog_ioc_cid)
    return


def configure_chip_id(
    controller: larpix.Controller, io_group: int, ioc: int, chip_id: int, asic_version: int | str
) -> larpix.Key:
    """
    Parameters
    ----------
    controller : larpix.Controller
        The LArPix Controller to configure the chip on.
    io_group : int
        The IO group number of the chip.
    ioc : int
        The IO channel number of the chip.
    chip_id : int
        The chip ID number of the chip.
    asic_version : int | str
        The ASIC version of the chip.

    Returns
    -------
    larpix.Key
        The configured chip's LArPix Key.
    """
    setup_key: larpix.Key = larpix.key.Key(io_group, ioc, 1)
    if setup_key not in controller.chips:
        controller.add_chip(setup_key, version=asic_version)
    controller[setup_key].config.chip_id = chip_id
    controller.write_configuration(setup_key, "chip_id")
    controller.write_configuration(setup_key, "chip_id")
    controller.remove_chip(setup_key)
    chip_key: larpix.Key = larpix.key.Key(io_group, ioc, chip_id)
    if chip_key not in controller.chips:
        controller.add_chip(chip_key, version=asic_version)
    controller[chip_key].config.chip_id = chip_id
    return chip_key


def configure_root_chip(
    controller: larpix.Controller,
    chip_key: larpix.Key,
    asic_version: int | str,
    v_cm_lvds_tx: int,
    tx_diff: int,
    tx_slice: int,
    r_term: int,
    i_rx: int,
):
    if asic_version != 3:
        return

    registers = []
    for idx in range(4):
        setattr(controller[chip_key].config, f"i_rx{idx}", i_rx)
        registers.append(controller[chip_key].config.register_map[f"i_rx{idx}"])
        setattr(controller[chip_key].config, f"r_term{idx}", r_term)
        registers.append(controller[chip_key].config.register_map[f"r_term{idx}"])
        setattr(controller[chip_key].config, f"v_cm_lvds_tx{idx}", v_cm_lvds_tx)
        registers.append(controller[chip_key].config.register_map[f"v_cm_lvds_tx{idx}"])
    for reg in registers:
        controller.write_configuration(chip_key, reg)
    for reg in registers:
        controller.write_configuration(chip_key, reg)
    controller[chip_key].config.enable_posi = [0] * 4
    controller[chip_key].config.enable_posi[3] = 1
    controller.write_configuration(chip_key, "enable_posi")
    controller.write_configuration(chip_key, "enable_posi")
    controller[chip_key].config.i_tx_diff2 = tx_diff
    controller.write_configuration(chip_key, "i_tx_diff2")
    controller.write_configuration(chip_key, "i_tx_diff2")
    controller[chip_key].config.tx_slices2 = tx_slice
    controller.write_configuration(chip_key, "tx_slices2")
    controller.write_configuration(chip_key, "tx_slices2")
    controller[chip_key].config.enable_piso_downstream = [0] * 4
    controller[chip_key].config.enable_piso_downstream[2] = 1
    controller.write_configuration(chip_key, "enable_piso_downstream")
    controller[chip_key].config.enable_piso_upstream = [0] * 4
    controller.write_configuration(chip_key, "enable_piso_upstream")
    return


def setup_root(
    controller: larpix.Controller,
    io: larpix.io.PACMAN_IO,
    io_group: int,
    io_channel: int,
    chip_id: int,
    verbose: bool,
    asic_version: int | str,
    v_cm_lvds_tx: int,
    tx_diff: int,
    tx_slice: int,
    r_term: int,
    i_rx: int,
) -> larpix.Key | None:

    chip_key: larpix.Key = configure_chip_id(
        controller, io_group, io_channel, chip_id, asic_version
    )
    if verbose:
        print("Setting up root: ", chip_key)
    asic.disable_chip_csa_trigger(controller, chip_key)
    configure_root_chip(
        controller, chip_key, asic_version, v_cm_lvds_tx, tx_diff, tx_slice, r_term, i_rx
    )

    pacman.enable_pacman_uart_from_io_channel(io, io_group, io_channel)

    if verbose:
        print("reconcile config")
        print(chip_key, "downstream enabled:", controller[chip_key].config.enable_piso_downstream)

    ok, diff = utility.reconcile_configuration(controller, chip_key, verbose)
    if ok:
        if verbose:
            print(chip_key, " configured")
        return chip_key

    if verbose:
        print(chip_key, " NOT configured")
    uart.reset_uarts(controller, chip_key, verbose)
    controller.remove_chip(chip_key)
    return None


def append_upstream_chip_ids(io_channel: int, chip_id: int, waitlist: set[int]) -> set[int]:
    addendum: set[int] = waitlist
    adjustments: tuple[int] = (0, -10, 10, -20 if io_channel % 4 == 0 else 20)
    chip_upper_bounds: tuple[int, ...] = (171, 51, 91, 131)
    for idx in range(chip_id, chip_upper_bounds[io_channel % 4]):
        for adjustment in adjustments:
            addendum.add(idx + adjustment)
    return addendum


# FIXME AEO: This function is copied in multiple places.
def find_daughter_id(parent_piso: int, parent_chip_id: int) -> int:
    if parent_piso == 3:
        daughter_id = parent_chip_id - 10
    if parent_piso == 1:
        daughter_id = parent_chip_id + 10
    if parent_piso == 0:
        daughter_id = parent_chip_id + 1
    if parent_piso == 2:
        daughter_id = parent_chip_id - 1
    return daughter_id


def initial_network(
    controller: larpix.Controller,
    io: larpix.io.PACMAN_IO,
    io_group: int,
    root_keys: list[larpix.Key],
    verbose: bool,
    asic_version: int | str,
    v_cm_lvds_tx: int,
    tx_diff: int,
    tx_slice: int,
    r_term: int,
    i_rx: int,
    exclude: dict[str, list[int]] | None = None,
    exclude_links: dict[str, list[list[int]]] | None = None,
):
    root_ioc: list[int] = [rk.io_channel for rk in root_keys]
    waitlist: set[int] = set()
    cnt_configured, cnt_unconfigured = 0, 0
    firstIteration: bool = True

    for root in root_keys:
        if firstIteration == False:
            print("\n CONFIGURED: ", cnt_configured, "\t UNCONFIGURED: ", cnt_unconfigured)

        pacman.enable_pacman_uart_from_io_channel(io, io_group, root.io_channel)
        ok, diff = utility.reconcile_configuration(controller, root, verbose)
        if ok:
            cnt_configured += 1
        if not ok:
            waitlist = append_upstream_chip_ids(root.io_channel, root.chip_id, waitlist)
            cnt_unconfigured = len(waitlist)
            print("Parent ", root, " failed to configure")
            continue
        if verbose:
            print(
                root,
                "\tconfigured: ",
                cnt_configured,
                "\t unconfigured: ",
                cnt_unconfigured,
            )
        pacman.disable_all_pacman_uart(io, io_group)

        bail: bool = False
        last_chip_id: int = root.chip_id
        last_daughter: list[tuple[int, int]] = []
        while last_chip_id <= root.chip_id + 29:
            if bail == True:
                break
            excluded: bool = False
            ok_daughters: list[int] = []
            for parent_piso_us in [0, 1, 3]:
                if bail == True:
                    break
                excluded = False
                daughter_id = find_daughter_id(parent_piso_us, last_chip_id)
                if verbose:
                    print("LOOKING AT DAUGHTER: ", daughter_id)
                # UGLY HACK
                if (last_chip_id, daughter_id) not in last_daughter:
                    last_daughter.append((last_chip_id, daughter_id))
                else:
                    bail = True
                if exclude is not None and (
                    daughter_id in exclude[str(utility.io_channel_to_tile(root.io_channel))]
                ):
                    print("bailing due to excluded chip!")
                    bail = True
                    excluded = True
                if verbose:
                    print(
                        "last chip id: ",
                        last_chip_id,
                        "\tdaughter chip id: ",
                        daughter_id,
                    )

                if daughter_id < 11 or daughter_id > 170:
                    continue
                if last_chip_id % 10 == 1 and daughter_id % 10 == 0:
                    continue
                if last_chip_id % 10 == 0 and daughter_id == last_chip_id + 1:
                    continue

                if exclude_links is not None:
                    skip_link: bool = False
                    for link in exclude_links[str(utility.io_channel_to_tile(root.io_channel))]:
                        if link[0] == last_chip_id and link[1] == daughter_id:
                            print("Will skip: ", link)
                            skip_link = True
                            break
                        if link[0] == daughter_id and link[1] == last_chip_id:
                            print("Will skip: ", link)
                            skip_link = True
                            break
                    if skip_link:
                        print("Skipping link: ", (last_chip_id, parent.chip_id))
                        continue

                # Manual re-routing to avoid issues on 10x16 v2d tiles
                # if daughter_id == 27 and last_chip_id == 26: continue
                # if daughter_id == 158 and last_chip_id == 157: continue
                cks: list[int] = []
                for ck in controller.chips:
                    if ck.io_channel in root_ioc:
                        cks.append(ck.chip_id)
                if daughter_id in cks:
                    continue
                parent: larpix.Key = larpix.key.Key(root.io_group, root.io_channel, last_chip_id)
                if parent not in controller.chips:
                    continue
                daughter: larpix.Key = larpix.key.Key(root.io_group, root.io_channel, daughter_id)

                ok, diff = uart.setup_parent_piso(
                    controller, io, parent, daughter, verbose, tx_diff, tx_slice
                )
                if not ok or excluded:
                    print("\t\t==> PARENT PISO US ", parent, "failed to configure")
                    uart.disable_parent_piso_us(
                        controller, parent, daughter, verbose, tx_diff, tx_slice
                    )
                    waitlist = append_upstream_chip_ids(root.io_channel, daughter.chip_id, waitlist)
                    cnt_unconfigured = len(waitlist)
                    if verbose:
                        print(
                            daughter,
                            "\tconfigured: ",
                            cnt_configured,
                            "\t unconfigured: ",
                            cnt_unconfigured,
                        )
                    bail = True
                    continue

                ok, diff, piso = uart.setup_daughter(
                    controller,
                    io,
                    parent,
                    daughter,
                    verbose,
                    asic_version,
                    v_cm_lvds_tx,
                    tx_diff,
                    tx_slice,
                    r_term,
                    i_rx,
                )

                if ok:
                    cnt_configured += 1
                    if verbose:
                        print(
                            daughter,
                            "\tconfigured: ",
                            cnt_configured,
                            "\t unconfigured: ",
                            cnt_unconfigured,
                        )
                    ok_daughters.append(daughter.chip_id)
                    # last_chip_id = daughter.chip_id
                if not ok:
                    print("\t\t==> DAUGHTER ", daughter, "failed to configure")
                    uart.reset_uarts(controller, daughter, verbose)
                    uart.disable_parent_piso_us(
                        controller, parent, daughter, verbose, tx_diff, tx_slice
                    )
                    uart.disable_parent_posi(controller, parent, daughter, verbose)
                    controller.remove_chip(daughter)

                    if parent_piso_us == 0:
                        waitlist = append_upstream_chip_ids(
                            root.io_channel, daughter.chip_id, waitlist
                        )
                        bail = True
                    if parent_piso_us != 0:
                        cnt_unconfigured = len(waitlist)
                        print(
                            daughter,
                            "\tconfigured: ",
                            cnt_configured,
                            "\t unconfigured ",
                            cnt_unconfigured,
                        )
                pacman.disable_all_pacman_uart(io, io_group)
            if len(ok_daughters) > 0:
                ok_daughters.sort()
                # 0*len(ok_daughters)//2
                last_chip_id = ok_daughters[len(ok_daughters) // 2]
                # last_chip_id = ok_daughters[0]
            else:
                if verbose:
                    print("STOPPING AT: ", last_chip_id)
        firstIteration = False
    return


def find_waitlist(c, io_group, ioc_range):
    network = {}
    waitlist = []
    for chip_key in c.chips:
        if chip_key.io_group != io_group:
            continue
        if chip_key.io_channel not in ioc_range:
            continue
        network[chip_key.chip_id] = chip_key
    for chip_id in range(11, 171):
        if chip_id not in network:
            waitlist.append(chip_id)
    return waitlist, network


# FIXME AEO: This function is copied in multiple places.
def find_potential_parents(
    chip_id: int, network: dict[int, larpix.Key], verbose: bool
) -> list[larpix.Key]:
    """
    Find the potential parent chip Keys from the network.

    Parameters
    ----------
    chip_id : int
        The chip ID to find the parents for.
    network : dict[int, larpix.Key]
        A mapping from chip ID to chip Key.
    verbose : bool
        Not used.

    Returns
    -------
    list[larpix.Key]
        Potential parents to the given chip ID.
    """
    parents: list[larpix.Key] = []
    for i in [-1, 1, 10, -10]:
        if chip_id % 10 == 0 and (chip_id + i) % 10 == 1:
            continue
        if (chip_id + i) % 10 == 0 and chip_id % 10 == 1:
            continue
        if chip_id + i in network:
            parents.append(network[chip_id + i])
    return parents


def iterate_waitlist(
    controller: larpix.Controller,
    io: larpix.io.PACMAN_IO,
    io_group: int,
    io_channels: list[int],
    verbose: bool,
    asic_version: str | int,
    v_cm_lvds_tx: int,
    tx_diff: int,
    tx_slice: int,
    r_term: int,
    i_rx: int,
    exclude: dict[str, list[int]] | None = None,
    exclude_links: dict[str, list[list[int]]] | None = None,
):
    if verbose:
        print("\n\n----- Iterating waitlist ----\n")
    flag: bool = True
    while flag == True:
        waitlist, network = find_waitlist(controller, io_group, io_channels)
        n_waitlist = len(waitlist)
        outstanding: list[tuple[larpix.Key, int]] = []

        for chip_id in waitlist:
            potential_parents: list[larpix.Key] = find_potential_parents(chip_id, network, verbose)
            for parent in potential_parents:
                daughter = larpix.key.Key(parent.io_group, parent.io_channel, chip_id)
                if exclude is not None and (
                    chip_id in exclude[str(utility.io_channel_to_tile(parent.io_channel))]
                ):
                    continue

                if exclude_links is not None:
                    skip_link: bool = False
                    for link in exclude_links[str(utility.io_channel_to_tile(parent.io_channel))]:
                        if link[0] == chip_id and link[1] == parent.chip_id:
                            print("Will skip: ", link)
                            skip_link = True
                            break
                        if link[0] == parent.chip_id and link[1] == chip_id:
                            print("Will skip: ", link)
                            skip_link = True
                            break
                    if skip_link:
                        print("Skipping link: ", (chip_id, parent.chip_id))
                        continue

                # Manual re-routing to avoid issues on 10x16 v2d tiles
                if chip_id == 27 and parent.chip_id == 26:
                    continue
                if chip_id == 158 and parent.chip_id == 157:
                    continue

                ok, diff = uart.setup_parent_piso(
                    controller, io, parent, daughter, verbose, tx_diff, tx_slice
                )
                if not ok:
                    print("\t\t==> PARENT PISO US ", parent, "failed to configure")
                    uart.disable_parent_piso_us(
                        controller, parent, daughter, verbose, tx_diff, tx_slice
                    )
                    pacman.disable_all_pacman_uart(io, io_group)
                    continue

                ok, diff, piso = uart.setup_daughter(
                    controller,
                    io,
                    parent,
                    daughter,
                    verbose,
                    asic_version,
                    v_cm_lvds_tx,
                    tx_diff,
                    tx_slice,
                    r_term,
                    i_rx,
                )
                if ok:
                    waitlist.remove(chip_id)
                    if verbose:
                        print("WAITLIST RESOLVED\t", daughter)
                    break
                if not ok:
                    print("\t\t==> DAUGHTER ", daughter, " failed to configure")
                    uart.reset_uarts(controller, daughter, verbose)
                    uart.disable_parent_piso_us(
                        controller, parent, daughter, verbose, tx_diff, tx_slice
                    )
                    uart.disable_parent_posi(controller, parent, daughter, verbose)
                    controller.remove_chip(daughter)
                    outstanding.append((daughter, piso))
                pacman.disable_all_pacman_uart(io, io_group)

        if n_waitlist == len(waitlist):
            print("\n", len(waitlist), " NON-CONFIGURED chips\n", waitlist, "\n")
            flag = False
        else:
            if verbose:
                print("\n\n*****RE-TESTING ", len(waitlist), " CHIPS\n", waitlist)
    return outstanding


def configure_asic_network_links(controller) -> larpix.Controller:
    for chip_key in controller.chips:
        piso_us: list[int] = controller[chip_key].config.enable_piso_upstream
        uart_adjustments: tuple[int, int, int, int] = (1, 10, -1, -10)
        for idx in range(len(piso_us)):
            if piso_us[idx] != 1:
                continue
            daughter_chip_id: int = chip_key.chip_id + uart_adjustments[idx]
            controller.add_network_link(
                chip_key.io_group,
                chip_key.io_channel,
                "miso_us",
                (chip_key.chip_id, daughter_chip_id),
                idx,
            )
        piso_ds = controller[chip_key].config.enable_piso_downstream
        for idx in range(len(piso_ds)):
            if piso_ds[idx] != 1:
                continue
            daughter_chip_id = chip_key.chip_id + uart_adjustments[idx]
            controller.add_network_link(
                chip_key.io_group,
                chip_key.io_channel,
                "miso_ds",
                (chip_key.chip_id, daughter_chip_id),
                idx,
            )
        posi: list[int] = controller[chip_key].config.enable_posi
        uart_adjustments = (-10, 1, 10, -1)
        for idx in range(len(posi)):
            if posi[idx] != 1:
                continue
            mother_chip_id: int = chip_key.chip_id + uart_adjustments[idx]
            controller.add_network_link(
                chip_key.io_group,
                chip_key.io_channel,
                "mosi",
                (chip_key.chip_id, mother_chip_id),
                idx,
            )
    return controller


def miso_us_chip_id_list(
    chip2chip_pair: tuple[str, str] | tuple[int, int], miso_us: list[Any]
) -> list[Any]:
    if chip2chip_pair[0] == "ext" or chip2chip_pair[1] == "ext":
        miso_us[3] = chip2chip_pair[1]
        return miso_us
    assert isinstance(chip2chip_pair[0], int) and isinstance(chip2chip_pair[1], int)
    if chip2chip_pair[1] - chip2chip_pair[0] == -1:
        miso_us[1] = chip2chip_pair[1]  # piso 2
    if chip2chip_pair[1] - chip2chip_pair[0] == 1:
        miso_us[3] = chip2chip_pair[1]  # piso 0
    if chip2chip_pair[1] - chip2chip_pair[0] == -10:
        miso_us[0] = chip2chip_pair[1]  # piso 3
    if chip2chip_pair[1] - chip2chip_pair[0] == 10:
        miso_us[2] = chip2chip_pair[1]  # piso 1
    return miso_us


def write_network_to_file(
    controller: larpix.Controller,
    file_prefix: str,
    io_group_pacman_tile: dict[int, list[int]],
    unconfigured: list[tuple[larpix.Key, int]],
    layout: str = "2.5.1",
    asic_version: str = "3",
) -> str:

    d: dict[str, Any] = dict()
    d["_config_type"] = "controller"
    d["name"] = file_prefix
    d["asic_version"] = asic_version
    d["layout"] = layout

    controller = configure_asic_network_links(controller)
    d["network"] = {}
    for iog in io_group_pacman_tile:
        if iog not in controller.network:
            continue
        d["network"][iog] = {}
        io_channels: list[int] = utility.tile_to_io_channel(io_group_pacman_tile[iog])
        for ioc in io_channels:
            d["network"][iog][ioc] = {}
            d["network"][iog][ioc]["nodes"] = []
            for node in list(controller.network[iog][ioc]["miso_us"]):
                temp: dict[str, Any] = {}
                temp["chip_id"] = node
                miso_us = [None] * 4
                for edge in list(controller.network[iog][ioc]["miso_us"].edges()):
                    for chip2chip_pair in controller.network[iog][ioc]["miso_us"].edges(edge):
                        if chip2chip_pair[0] == node:
                            miso_us_chip_id_list(chip2chip_pair, miso_us)
                temp["miso_us"] = miso_us
                if controller.network[iog][ioc]["miso_us"].nodes[node]["root"] == True:
                    temp["root"] = True
                d["network"][iog][ioc]["nodes"].append(temp)
    d["network"]["miso_us_uart_map"] = [3, 2, 1, 0]
    d["network"]["miso_ds_uart_map"] = [1, 0, 3, 2]
    d["network"]["mosi_uart_map"] = [2, 1, 0, 3]

    d["missing"] = {}
    for pair in unconfigured:
        key: larpix.Key = pair[0]
        if key.io_group not in d["missing"]:
            d["missing"][key.io_group] = {}
        if key.io_channel not in d["missing"][key.io_group]:
            d["missing"][key.io_group][key.io_channel] = {}
        if key.chip_id not in d["missing"][key.io_group][key.io_channel]:
            d["missing"][key.io_group][key.io_channel][key.chip_id] = []
        d["missing"][key.io_group][key.io_channel][key.chip_id].append(pair[1])

    now: str = datetime_now()
    if file_prefix != None:
        fname = file_prefix + "-hydra-network.json"
    if file_prefix == None:
        fname = "network-" + now + ".json"
    with open(fname, "w") as out:
        json.dump(d, out, indent=4)
    print("network JSON: ", fname)

    return fname


def network_v3(
    controller_config: str,
    pacman_config: Path = Path("configs/io/pacman.json"),
    tiles=None,
    verbose=False,
) -> larpix.Controller:
    controller: larpix.Controller = larpix.Controller()
    controller.io = larpix.io.PACMAN_IO(config_filepath=pacman_config, relaxed=True, asic_version=3)

    if controller_config is None:
        raise RuntimeError("No controller config specified!")
    else:
        controller.load(controller_config)

    for io_group, io_channels in controller.network.items():
        pacman.disable_all_pacman_uart(controller.io, io_group)
        if tiles is None:
            if verbose:
                print("resetting io group:", io_group)
            controller.io.reset_larpix(length=2048, io_group=io_group)
            time.sleep(2048 * (1 / (10e6)))
            controller.io.reset_larpix(length=2048, io_group=io_group)
            time.sleep(2048 * (1 / (10e6)))
        else:
            if verbose:
                print("resetting tiles {} on io group:".format(tiles), io_group)
            controller.io.reset_tiles(tiles=tiles, length=2048, io_group=io_group)
            time.sleep(2048 * (1 / (10e6)))
            controller.io.reset_tiles(tiles=tiles, length=2048, io_group=io_group)
            time.sleep(2048 * (1 / (10e6)))
    # throttle the data rate to insure no FIFO collisions
    controller.io.group_packets_by_io_group = False
    for io_group, io_channels in controller.network.items():
        for io_channel in io_channels:
            if tiles is not None:
                if utility.io_channel_to_tile(io_channel) not in tiles:
                    continue
            controller.init_network(
                io_group,
                io_channel,
                modify_mosi=True,
                tx_slices=tx_slices,
                i_tx_diff=i_tx_diff,
            )

    # write tx, rx, etc configs
    for chip_key in controller.chips:
        if tiles is not None:
            if utility.io_channel_to_tile(chip_key.io_channel) not in tiles:
                continue

        registers = []
        # print('Settin registers for ', chip_key)
        for idx in range(4):
            setattr(controller[chip_key].config, f"i_rx{idx}", i_rx)
            registers.append(controller[chip_key].config.register_map[f"i_rx{idx}"])
            setattr(controller[chip_key].config, f"r_term{idx}", r_term)
            registers.append(controller[chip_key].config.register_map[f"r_term{idx}"])
            setattr(controller[chip_key].config, f"i_tx_diff{idx}", i_tx_diff)
            registers.append(controller[chip_key].config.register_map[f"i_tx_diff{idx}"])
            setattr(controller[chip_key].config, f"tx_slices{idx}", tx_slices)
            registers.append(controller[chip_key].config.register_map[f"tx_slices{idx}"])
            setattr(controller[chip_key].config, f"v_cm_lvds_tx{idx}", v_cm_lvds_tx)
            registers.append(controller[chip_key].config.register_map[f"v_cm_lvds_tx{idx}"])

        for reg in registers:
            controller.write_configuration(chip_key, reg, connection_delay=0.005)
            controller.write_configuration(chip_key, reg, connection_delay=0.005)

    # issue soft reset (resets state machines, configuration memory untouched)
    for io_group, io_channels in controller.network.items():
        controller.io.reset_larpix(length=24, io_group=io_group)

    return controller


def network_new_controller_by_io_group(
    io_group: int,
    controller_config: str,
    tiles: set[int] | None = None,
    use_keys: list[larpix.Key] | None = None,
    **kwargs
) -> tuple[list[list[larpix.Key]], larpix.Controller]:
    """
    Create a new LArPix Controller for the given IO group and initialize its chip network.

    Parameters
    ----------
    io_group : int
        The IO group number that is being initialized.
    controller_config : str
        The controller configuration path to use for the initialization.
    tiles : set[int] | None
        A list of tile numbers to configure. If None, configure all tiles for the IO group. **Only
        used by v3 chips.**
    use_keys : list[larpix.Key] | None
        Specific chip keys to use as part of the initialization. Chip keys that belong to the IO
        group and are _not_ in this list are skipped.

    Returns
    -------
    tuple[list[list[larpix.Key]], larpix.Controller]
        A list of the networked LArPix chip keys, groupe by IO group and IO channel number, and
        the initialized LArPix Controller for this network.
    """
    controller: larpix.Controller
    match kwargs["io_group_asic_version_"][io_group]:
#        case 2 | "lightpix-1":
#            controller = network.network_v2a(controller_config)
#        case "2b" | "2d":
#            controller = network_FSD.network_v2b(controller_config)
        case 3:
            controller = network_v3(controller_config, tiles=tiles)
        case _:
            raise RuntimeError(
                "RUN_CONFIG.json has an unsupported IO group ASIC version: "
                f"{kwargs['io_group_asic_version_'][io_group]}. Supported "
                "versions are: 3."
            )

    network_keys = utility.get_chips_by_io_group_io_channel(
        controller_config, use_keys=use_keys
    )
    return network_keys, controller


def network_by_io_group(
    io_group: int,
    controller_config: str,
    config_path: Path | None,
    update_default: bool,
    verbose: bool,
    **kwargs,
) -> tuple[Path, list[list[larpix.Key]]]:
    """
    Initialize the LArPix chip network by IO group.

    Parameters
    ----------
    io_group : int
        The IO group number to initialize.
    controller_config : str
        The LArPix controller configuration to use for this IO group.
    config_path : Path | None
        A path to write the configuration to.
    update_default : bool
        Flag whether to update the default configuration or not.
    verbose : bool

    Returns
    -------
    tuple[Path, list[list[larpix.Key]]
        A path for the configuration that was used and a list of LArPix chip Keys grouped by
        IO group and IO channel.
    """
    if verbose:
        print(f"Configuring {io_group=}")

    _ = utility.update_json(kwargs["network_config_paths_file_"], io_group, controller_config)

    network_keys, controller = network_new_controller_by_io_group(io_group, controller_config, **kwargs)

    update_now: bool = False
    config = utility.get_from_json(kwargs["default_asic_config_paths_file_"], io_group)
    if update_default or config is None:
        config_path = config_loader.write_config_to_file(controller, config_path)
        update_now = True

    default_config: Path
    if update_now:
        _ = utility.update_json(
            kwargs["default_asic_config_paths_file_"], io_group, config_path
        )
        default_config = Path(config_path)
    else:
        default_config = Path(
            utility.get_from_json(kwargs["default_asic_config_paths_file_"], io_group)
        )
    _ = utility.update_json(kwargs["asic_config_paths_file_"], io_group, default_config)
    return default_config, network_keys


def network_larpix_tile(
    tile: int, io_group: int, controller: larpix.Controller, verbose: bool, **kwargs
) -> None:
    """
    Network the LArPix tile using the given controller.

    Parameters
    ----------
    tile : int
        The tile ID number to use.
    io_group : int
        The IO group number of the tile.
    controller : larpix.Controller
        The LArPix controller that controls the tile.
    verbose : bool
        Flag to print steps.
    """
    root_keys: list[larpix.Key] = []
    io_channels: list[int] = utility.tile_to_io_channel([tile])
    for io_channel in io_channels:
        channel_id: int = V3_10X16_ROOT_IDS[(io_channel - 1) % 4]
        if channel_id in kwargs["iog_exclude"][io_group][str(tile)]:
            continue
        network_ext_node(
            controller, io_group, io_channel, channel_id
        )
        candidate_root: larpix.Key | None = setup_root(
            controller,
            controller.io,
            io_group,
            io_channel,
            channel_id,
            verbose,
            ASIC_VERSION,
            kwargs["v_cm_lvds_tx"],
            kwargs["tx_diff"],
            kwargs["tx_slice"],
            kwargs["r_term"],
            kwargs["i_rx"],
        )
        if candidate_root is not None:
            root_keys.append(candidate_root)

    if verbose:
        print(f"\n\nTile {tile} ROOT KEYS: ", root_keys)

    iog_tile_to_root_keys: dict[tuple[int, int], list[larpix.Key]] = (
        utility.partition_chip_keys_by_io_group_tile(root_keys)
    )

    for (iog, _), tile_root_keys in iog_tile_to_root_keys.items():
        initial_network(
            controller,
            controller.io,
            iog,
            tile_root_keys,
            verbose,
            ASIC_VERSION,
            kwargs["v_cm_lvds_tx"],
            kwargs["tx_diff"],
            kwargs["tx_slice"],
            kwargs["r_term"],
            kwargs["i_rx"],
            exclude=kwargs["iog_exclude"][io_group],
            exclude_links=kwargs["iog_exclude_links"][io_group],
        )

    unconfigured: list[tuple[larpix.Key, int]] = iterate_waitlist(
        controller,
        controller.io,
        io_group,
        utility.tile_to_io_channel([tile]),
        verbose,
        ASIC_VERSION,
        kwargs["v_cm_lvds_tx"],
        kwargs["tx_diff"],
        kwargs["tx_slice"],
        kwargs["r_term"],
        kwargs["i_rx"],
        exclude=kwargs["iog_exclude"][io_group],
        exclude_links=kwargs["iog_exclude_links"][io_group],
    )

    network_file: str = write_network_to_file(
        controller,
        f"iog_{io_group}-tile_{tile}",
        {io_group: [tile]},
        unconfigured,
        asic_version=ASIC_VERSION,
    )

#    plot_hydra_network_10x16.main(network_file, io_group=io_group)
