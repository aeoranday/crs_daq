### FIX ME:
### (1) change version to pacman version (discriminate from asic version)
### (2) substitute inversion table for hex(0x0201c+0x01000*ioc)
### (3) debug enable_pacman_uart bit declaration
import time

import larpix.io

from crs_daq.base import utility
from crs_daq.runenv import runenv as RUN


##########################################################################
# ---------------PACMAN UART INVERSION/DISABLE/ENABLE---------------------#
##########################################################################
# Temporary rev5 firmware
# rx_en register: 0x201c
# 1: disable
# 0: enable (default)


def invert_pacman_uart(
    io: larpix.io.PACMAN_IO, io_group: int, asic_version: int | str, tile: list[int]
) -> None:
    if asic_version != "2b":
        return
    inversion_registers: dict[int, int] = {
        1: 0x0301C,
        2: 0x0401C,
        3: 0x0501C,
        4: 0x0601C,
        5: 0x0701C,
        6: 0x0801C,
        7: 0x0901C,
        8: 0x0A01C,
        9: 0x0B01C,
        10: 0x0C01C,
        11: 0x0D01C,
        12: 0x0E01C,
        13: 0x0F01C,
        14: 0x1001C,
        15: 0x1101C,
        16: 0x1201C,
        17: 0x1301C,
        18: 0x1401C,
        19: 0x1501C,
        20: 0x1601C,
        21: 0x1701C,
        22: 0x1801C,
        23: 0x1901C,
        24: 0x1A01C,
        25: 0x1B01C,
        26: 0x1C01C,
        27: 0x1D01C,
        28: 0x1E01C,
        29: 0x1F01C,
        30: 0x2001C,
        31: 0x2101C,
        32: 0x2201C,
    }
    io_channel: list[int] = utility.tile_to_io_channel(tile)
    for ioc in io_channel:
        io.set_reg(inversion_registers[ioc], 0b11, io_group=io_group)
    return


def convert_io_channel_to_uart(io_channel: int) -> int | None:
    io_channel_to_uart: dict[int, int | None] = {
        1: 1,
        2: 2,
        3: 3,
        4: 4,
        5: 5,
        6: 6,
        7: 7,
        8: 8,
        9: 9,
        10: 10,
        11: 11,
        12: None,
        13: 12,
        14: 13,
        15: 14,
        16: None,
        17: 15,
        18: 16,
        19: 17,
        20: None,
        21: 18,
        22: 19,
        23: 20,
        24: None,
        25: 21,
        26: 22,
        27: 23,
        28: None,
        29: 24,
        30: 25,
        31: 26,
        32: None,
        33: 27,
        34: 28,
        35: 29,
        36: None,
        37: 30,
        38: 31,
        39: 32,
        40: None,
    }
    return io_channel_to_uart[io_channel]


def enable_pacman_uart_from_io_channel(
    io: larpix.io.PACMAN_IO, io_group: int, io_channel: int | list[int]
) -> None:
    bits: list[str] = list("11111111111111111111111111111111")

    uart: None | list[int | None] = None
    if isinstance(io_channel, int):
        uart = [convert_io_channel_to_uart(io_channel)]

    if isinstance(io_channel, list):
        uart = [convert_io_channel_to_uart(io_ch) for io_ch in io_channel]

    if uart is None:
        return

    for u in uart:
        if u is None:
            continue
        bits[-1 * u] = "0"
    io.set_reg(0x201C, int("".join(bits), 2), io_group=io_group)
    return


def enable_all_pacman_uart_from_io_group(
    io: larpix.io.PACMAN_IO, io_group: int, true_all: bool = False
) -> None:
    bits: list[str] = list("00000000000000000000000000000000")
    if not true_all:
        enable_pacman_uart_from_tile(io, io_group, RUN.config["io_group_pacman_tile_"][io_group])
    else:
        io.set_reg(0x201C, int("".join(bits), 2), io_group=io_group)
    return


def enable_pacman_uart_from_tile(
    io: larpix.io.PACMAN_IO, io_group: int, tile: list[int]
) -> None:
    bits: list[str] = list("11111111111111111111111111111111")
    io_channel: list[int] = utility.tile_to_io_channel(tile)
    for ioc in io_channel:
        uart: int | None = convert_io_channel_to_uart(ioc)
        if uart is None:
            continue
        bits[-1 * uart] = "0"
    io.set_reg(0x201C, int("".join(bits), 2), io_group=io_group)
    return


def disable_all_pacman_uart(io: larpix.io.PACMAN_IO, io_group: int) -> None:
    io.set_reg(0x201C, 0xFFFFFFFF, io_group=io_group)
    return


def set_packet_delay(io: larpix.io.PACMAN_IO, io_group: int, delay: int = 0xFF) -> None:
    for uart in range(32):
        reg: int = 0x03014 + uart * 0x1000
        v: int = (io.get_reg(reg, io_group=io_group) & 0xFF) + (delay << 8)
        io.set_reg(reg, v, io_group=io_group)
    return


##########################################################################
# ---------------------------POWER SET/READBACK---------------------------#
##########################################################################


def power_readback(
    io: larpix.io.PACMAN_IO, io_group: int, pacman_version: str, tile: list[int]
) -> dict[int, list[int]]:
    readback: dict[int, list[int]] = {}
    for i in tile:
        match pacman_version:
            case "v1rev5":
                vdda: int = io.get_reg(0x24030 + (i - 1), io_group=io_group)
                vddd: int = io.get_reg(0x24040 + (i - 1), io_group=io_group)
                idda: int = io.get_reg(0x24050 + (i - 1), io_group=io_group) // 4
                iddd: int = io.get_reg(0x24060 + (i - 1), io_group=io_group) // 4
                readback[i] = [vdda, idda, vddd, iddd]
            case "v1rev4":
                vdda = io.get_reg(0x24030 + (i - 1), io_group=io_group)
                vddd = io.get_reg(0x24040 + (i - 1), io_group=io_group)
                idda = int(io.get_reg(0x24050 + (i - 1), io_group=io_group) * 0.1)
                iddd = int(io.get_reg(0x24060 + (i - 1), io_group=io_group) >> 12)
            case "v1rev3" | "v1revS1":
                vdda = io.get_reg(0x00024001 + (i - 1) * 32 + 1, io_group=io_group)
                vdda = int(((vdda >> 16) >> 3) * 4)
                idda = io.get_reg(0x00024001 + (i - 1) * 32, io_group=io_group)
                idda = int(((idda >> 16) - (idda >> 31) * 65535) * 500 * 0.001)
                vddd = io.get_reg(0x00024001 + (i - 1) * 32 + 17, io_group=io_group)
                vddd = int(((vddd >> 16) >> 3) * 4)
                iddd = io.get_reg(0x00024001 + (i - 1) * 32 + 16, io_group=io_group)
                iddd = int(((iddd >> 16) - (iddd >> 31) * 65535) * 500 * 0.001)
            case _:
                print("WARNING: PACMAN version ", pacman_version, " unknown")
                return readback
        print(f"Tile {i:>2}  VDDA: {vdda:>4} mV  IDDA: {idda:>4} mA  VDDD: {vddd:>4} mV  IDDD: {iddd:>4} mA")
        readback[i] = [vdda, idda, vddd, iddd]
    return readback


def apply_pacman_v1rev5_patch(
    controller: larpix.Controller, tiles: list[int], io_group: int, verbose: bool
) -> None:
    """
    Apply register patch for PACMAN v1rev5.

    The PACMAN v1rev5 board has a specific set of registers that also need adjustments.

    Parameters
    ----------
    controller : larpix.Controller
        The LArPix controller used for register getting and setting.
    tiles : list[int]
        Tile numbers to augment.
    io_group : int
        The IO group number to augment.
    verbose : bool
        Prints additional processing info.
    """
    vddd_dac: list[int] = RUN.config["iog_VDDD_DAC"][io_group]
    vdda_dac: list[int] = RUN.config["iog_VDDA_DAC"][io_group]
    vddd_reg: int = 0x24020
    vdda_reg: int = 0x24010
    for pacman_tile in tiles:
        if verbose:
            print("powering pacman tile:", pacman_tile, "to", vddd_dac, vdda_dac)
        # set voltage dacs to 0V
        controller.io.set_reg(vddd_reg + (pacman_tile - 1), 0, io_group=io_group)
        controller.io.set_reg(vdda_reg + (pacman_tile - 1), 0, io_group=io_group)
        time.sleep(0.2)

        # set voltage dacs VDDD first
        controller.io.set_reg(
            vddd_reg + (pacman_tile - 1),
            vddd_dac[pacman_tile - 1],
            io_group=io_group,
        )
        controller.io.set_reg(
            vdda_reg + (pacman_tile - 1),
            vdda_dac[pacman_tile - 1],
            io_group=io_group,
        )


def configure_io_group(
    controller: larpix.Controller, io_group: int, verbose: bool, **kwargs
) -> None:
    """
    Configure the given IO group.

    Parameters
    ----------
    controller : larpix.Controller
        The LArPix controller used for register getting and setting.
    io_group : int
        The IO group number to augment.
    verbose : bool
        Prints additional processing info.
    """
    # read pacman information and metadata from RUNENV
    pacman_version: str = RUN.config["iog_pacman_version_"][io_group]
    tiles: list[int] = RUN.config["io_group_pacman_tile_"][io_group]

    if verbose:
        print("disabling tile power and clock")
    # disable tile power, LARPIX clock
    controller.io.set_reg(0x00000010, 0, io_group=io_group)
    controller.io.set_reg(0x00000014, 0, io_group=io_group)

    if verbose:
        print("setting up mclk")
    # set up mclk in pacman
    controller.io.set_reg(0x101C, 0x4, io_group=io_group)
    time.sleep(0.1)

    for io_chan in utility.tile_to_io_channel(tiles):
        uart: int | None = convert_io_channel_to_uart(io_chan)
        if uart is not None:
            controller.io.set_uart_clock_ratio(uart, 1)
            time.sleep(0.01)

    if verbose:
        print("enabling power")
    # enable pacman power
    controller.io.set_reg(0x00000014, 1, io_group=io_group)

    if pacman_version == "v1rev5":
        apply_pacman_v1rev5_patch(controller, tiles, io_group, verbose)

    if verbose:
        print("reset larpix for n cycles", kwargs["reset_cycles"])
    #   - set reset cycles

    controller.io.set_reg(0x1014, kwargs["reset_cycles"], io_group=io_group)
    #   - toggle reset bit

    clk_ctrl: int = controller.io.get_reg(0x1010, io_group=io_group)
    controller.io.set_reg(0x1010, clk_ctrl | 4, io_group=io_group)
    controller.io.set_reg(0x1010, clk_ctrl, io_group=io_group)

    # enable tile power
    for pacman_tile in tiles:
        tile_enable_val: int = controller.io.get_reg(
            0x00000010, io_group=io_group
        ) + pow(2, pacman_tile - 1)
        controller.io.set_reg(0x00000010, tile_enable_val, io_group)
        time.sleep(0.1)
        if verbose:
            print(f"enabling tilereg 0x10: {tile_enable_val:b}")

    if (asic_version := kwargs["io_group_asic_version_"][io_group]) == "2b":
        if verbose:
            print(f"inverting pacman uarts on {io_group=}")
        invert_pacman_uart(controller.io, io_group, asic_version, tiles)

    if verbose:
        _ = power_readback(
            controller.io,
            io_group,
            pacman_version,
            tiles,
        )
    #   - toggle reset bit
    controller.io.set_reg(0x1014, kwargs["reset_cycles"], io_group=io_group)
    clk_ctrl = controller.io.get_reg(0x1010, io_group=io_group)
    controller.io.set_reg(0x1010, clk_ctrl | 4, io_group=io_group)
    controller.io.set_reg(0x1010, clk_ctrl, io_group=io_group)
    # disable trigger forwarding
    controller.io.set_reg(0x2014, 0xFFFFFFFF, io_group=io_group)
    time.sleep(0.01)
    # Set sync mask
    controller.io.set_reg(0x18, 0x3FF, io_group=io_group)

    disable_all_pacman_uart(controller.io, io_group)

    set_packet_delay(controller.io, io_group)

    utility.update_json(kwargs["asic_config_paths_file_"], io_group, None)
    utility.update_json(kwargs["network_config_paths_file_"], io_group, None)
