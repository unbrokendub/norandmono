"""Reach the low Ratio FM detents with the stock pot scanner and the audio IRQ."""
import struct
import sys

import sysemu
from test_modnote_ui import booted


def main(image):
    m = booted(image)
    project = 0x200047F0

    def value(addr):
        return struct.unpack('<f', m.uc.mem_read(addr, 4))[0]

    m.pot_values[0] = 40000                    # select VCO1 pitch
    m.settle(110, audio=1)
    for _ in range(3):
        m.tap(2, audio=1)                      # TYPE from free to Ratio FM
    owner = struct.unpack('<I', m.uc.mem_read(project + 0x44 + 0x2E68, 4))[0]
    assert m.uc.mem_read(sysemu.UI + 0x92, 1)[0] == 0
    assert value(owner + 0x1A4) * 65536 == 3
    m.press(34)
    m.settle(50, audio=1)
    assert value(project + 0x5FCC) == 60
    # ADC input is inverted. Use both directions: the scanner has a
    # 384-count movement threshold as well as a 512-count bottom deadband.
    for adc, ratio in ((65535, .125), (64752, .25), (64000, .75), (64760, .5), (65535, .125)):
        m.pot_values[22] = adc
        m.settle(88, audio=1)
        raw = round(value(owner + 0x184) * 65536)
        hz = value(owner + 0x28 + 8)           # actual oscillator rate written by setRate
        print(f'ADC {adc} -> RATE {raw} -> {hz:.3f} Hz (C4 x {ratio})', flush=True)
        assert abs(hz - 261.625565 * ratio) < 0.05, (adc, raw, hz, ratio)
    assert not m.errors


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'build/firmware-patched.bin')
