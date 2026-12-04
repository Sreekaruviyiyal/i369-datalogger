"""i369 register map (from the i369 hardware manual).

Each parameter has a float-mode address and a long-mode address. Addresses
are register numbers; every value spans two registers.
"""
MAX_CHANNELS = 9
CHANNELS_PER_MODULE = 3
VARIANTS = (3, 6, 9)

MEASURE_FLOAT_BASE = 0x0100  # channel n at base + 2*(n-1)
MEASURE_LONG_BASE = 0x0300

# Per-channel parameter blocks (float addresses), channel n block = base + 20*(n-1)
CH_BLOCK_STRIDE = 20
CH_ZERO_POINT = 0
CH_COEFFICIENT = 2
CH_SENSITIVITY = 4
CH_HW_FULL = 6
CH_HW_ZERO = 8
CH_SENSOR_RANGE = 10
CH_BLOCK_LEN = 12  # registers covering zero point .. sensor range
# The same blocks in long mode start at 512. Firmware note: float address 0
# (channel 1's float block) returns live measurements on real loggers, so the
# channel blocks are always read in long mode.
CH_LONG_BASE = 512
SENSITIVITY_LONG_SCALE = 10000  # long 20000 = 2.0000 mV/V
FACTORY_HW_FULL = 202700  # manual default; a factory reset can leave it at 0
FACTORY_HW_ZERO = 0
# With the factory coefficient (50000) the logger's reading is ADC counts / 100.
COUNTS_PER_READING = 100.0
DEFAULT_COUNTS_PER_MVV = 202700 / 1.3


def reading_to_mvv(reading, counts_per_mvv: float = DEFAULT_COUNTS_PER_MVV):
    return reading * COUNTS_PER_READING / counts_per_mvv

# Global parameters, float-mode addresses
RS232_MODE = 180
RS232_FORMAT = 182
RS232_BAUD = 184
MACHINE_CODE = 186
SEND_INTERVAL = 188
RS485_MODE = 190
RS485_FORMAT = 192
RS485_BAUD = 194
ZERO_RANGE = 200
STABILITY_RANGE = 202
ZERO_TRACKING = 204
FILTER_MODE = 206
FILTER_COEFF = 208
DISPLAY_UNIT = 210
DECIMALS = 212
TEDS = 216

# Long-mode only
CAL_WEIGHT = 798  # 0x031E
COMMAND = 800  # 0x0320

# Command codes written to COMMAND
CMD_ZERO_BASE = 0  # zero channel n -> n (1..9)
CMD_ZERO_ALL = 10
CMD_CAL_WEIGHT_BASE = 10  # complete weight calibration channel n -> 10 + n
CMD_DIGITAL_CAL_BASE = 20  # -> 20 + n
CMD_FACTORY_RESET = 30

BAUD_RATES = (2400, 4800, 9600, 19200, 38400, 57600, 115200)
MODE_MODBUS = 0
MODE_UPLOAD_16 = 1
MODE_UPLOAD_32 = 2

DEVICE_SAMPLE_RATES = (10, 20, 80, 320)  # samples/s, set in hardware
DEVICE_MAX_RATE = 320

EDITABLE_PARAMS = {
    "Zero range (power-up)": (ZERO_RANGE, 0, 1000),
    "Stability range": (STABILITY_RANGE, 0, 100),
    "Zero tracking": (ZERO_TRACKING, 0, 20),
    "Filter mode (0 fixed, 1 variable, 2 FIR)": (FILTER_MODE, 0, 2),
    "Filter coefficient": (FILTER_COEFF, 1, 100),
    "Display decimals": (DECIMALS, 0, 4),
}


def measure_float_address(channel: int) -> int:
    return MEASURE_FLOAT_BASE + 2 * (channel - 1)


def channel_param_address(channel: int, offset: int) -> int:
    return CH_BLOCK_STRIDE * (channel - 1) + offset


def channel_param_long_address(channel: int, offset: int) -> int:
    return CH_LONG_BASE + CH_BLOCK_STRIDE * (channel - 1) + offset


CMD_HW_ZERO_SAVE_BASE = 50  # -> 50 + n
CMD_HW_FULL_SAVE_BASE = 60  # -> 60 + n
