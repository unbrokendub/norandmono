"""Follow WAVE through the panel, live slot, audio evaluator and Mod Note replay."""
import struct
import sys

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_S13, UC_ARM_REG_S15

import sysemu
from test_modnote_ui import booted


def check_audio_routes(m, first):
    # Both X-Env destinations for each inlined pitch/filter slot, plus all
    # four ADSR slots. In particular SUSTAIN and RELEASE are reversed in RAM.
    sites = {0x08114FB4: 4, 0x08114FC0: 0, 0x08114FD4: 13, 0x08114FDC: 9,
             0x08114FE4: 0, 0x08114FEC: 4, 0x08114FFC: 9, 0x08115008: 15,
             0x08115010: 16, 0x08115018: 14}
    slots = (0, 4, 9, 13, 14, 15, 16)
    waves = {slot: 17 - i for i, slot in enumerate(slots)}
    u = m.uc
    owners = struct.unpack('<19I', u.mem_read(0x20004834 + 0x2E68, 76))
    header = 0x08175200
    entry = int.from_bytes(u.mem_read(header + 0x248, 4), 'little') & ~1
    render = int.from_bytes(u.mem_read(header + 0xC8, 4), 'little') & ~1
    pending, seen = [], set()

    def route(u, address, *_):
        if address == entry:
            pending.append((u.reg_read(UC_ARM_REG_LR) & ~1) - 4)
        elif pending:
            site = pending.pop()
            slot = sites[site]
            assert u.reg_read(UC_ARM_REG_R0) == owners[slot]
            assert u.reg_read(UC_ARM_REG_R1) == waves[slot]
            seen.add(site)

    for address in (entry, render):
        u.hook_add(UC_HOOK_CODE, route, begin=address, end=address)
    u.ctl_flush_tb()
    for dest, key in enumerate((34, 36)):
        note = first + dest
        m.submit_event(0x0816489C, struct.pack('<HB', 0, note))
        m.settle(4)
        for slot in slots:
            for local, value in ((6, waves[slot]), (1, 53000), (5, 10000), (4, 55000), (8, dest)):
                m.submit_event(0x08164274, struct.pack('<HBBBxH', 0, note, slot, local, value))
                m.settle(3)
        m.press(key)
        m.settle(90, audio=1)
        m.release(key)
        m.settle(60, audio=1)
    assert seen == set(sites) and not pending


def main(image):
    m = booted(image)
    u = m.uc
    slot = int.from_bytes(u.mem_read(0x20004834 + 0x2E68, 4), 'little')
    samples = []

    # These are the two inlined VCO1 pitch arms in the real audio IRQ.
    # The standalone QuantizedLinAD evaluator never runs on this path.
    def result(u, address, *_):
        reg = UC_ARM_REG_S13 if address == 0x08114FE8 else UC_ARM_REG_S15
        samples.append(struct.unpack('<f', struct.pack('<I', u.reg_read(reg)))[0])

    for site in (0x08114FE8, 0x08114FC4):
        u.hook_add(UC_HOOK_CODE, result, begin=site, end=site)
    u.ctl_flush_tb()
    m.pot_values[0] = 40000
    m.settle(110, audio=1)
    for _ in range(3):
        m.tap(2, audio=1)
    m.pot_values[18] = 12000
    m.press(34)
    m.settle(60, audio=1)
    windows = []
    for wave in (*range(1, 18), 0):
        m.tap(3, audio=1)
        raw = round(struct.unpack('<f', u.mem_read(slot + 0x144, 4))[0] * 65536)
        assert raw == wave and u.mem_read(slot + 0x10D, 1)[0] == wave, (wave, raw)
        if wave < 5:
            continue
        samples.clear()
        m.settle(12, audio=1)
        assert len(samples) >= 300 and max(samples) - min(samples) > .05, (wave, len(samples))
        windows.append((min(samples), max(samples)))
    assert len(set(windows)) == 13, windows
    m.release(34)
    m.settle(40)
    # Store different WAVE IDs on two Mod Notes and alternate between them.
    m.chord(28, 29)
    assert u.mem_read(sysemu.UI + 0x84, 1)[0] == 2, 'Mod Note mode'
    first = 8 * u.mem_read(sysemu.UI + 0xe9, 1)[0]
    for note, wave in ((first, 5), (first + 1, 17)):
        m.submit_event(0x08164274, struct.pack('<HBBBxH', 0, note, 0, 6, wave))
        m.settle(15)
    for key, wave in ((34, 5), (36, 17), (34, 5)):
        m.press(key)
        m.settle(60, audio=1)
        restored = u.mem_read(slot + 0x10D, 1)[0]
        assert restored == wave, ('Mod Note', key, wave, restored)
        m.release(key)
        m.settle(40, audio=1)
    check_audio_routes(m, first)
    assert not m.errors
    print('WAVE 0..17, thirteen changing DSP outputs, Mod Notes 5/17/5:', windows)


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'build/firmware-patched.bin')
