"""Compare the hard-note walk and first CV samples against the p79 call sites."""
import struct
from pathlib import Path

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2

import sysemu
from test_modnote_switch import Rig, P, E, STOCK

SITES = ((0x08116160, 6), (0x08116172, 6))


def main():
    rig = Rig()
    m, uc = rig.m, rig.uc
    kick, hat = rig.index(34), rig.index(36)
    for slot, local, a, b in ((0, 0, 0x3000, 0xD000), (9, 0, 0x0800, 0xF800),
                              (0, 1, 0x2000, 0x8000), (0, 5, 0x9000, 0x7000),
                              (0, 7, 3, 2), (9, 6, 3, 0), (9, 8, 1, 0)):
        rig.param(kick, slot, local, a)
        rig.param(hat, slot, local, b)
    m.press(34)
    m.settle(25, audio=1)
    m.release(34)
    m.settle(3, audio=1)
    snap = m.snapshot()
    original = Path(STOCK).read_bytes()
    sites = [(a, bytes(uc.mem_read(a, n)), original[a - sysemu.BASE:a - sysemu.BASE + n])
             for a, n in SITES]
    assert all(new != old for _, new, old in sites)
    calls, setters, cv = [], [], []

    def full(u, *_):
        if (u.reg_read(UC_ARM_REG_LR) & ~1) == 0x08116178:
            calls.append((u.reg_read(UC_ARM_REG_R1), u.reg_read(UC_ARM_REG_R2)))

    def watch(addr, fn):
        uc.hook_add(UC_HOOK_CODE, fn, begin=addr, end=addr)

    watch(0x081156C4, full)
    watch(0x0811CBCA, lambda u, *_: setters.append(u.reg_read(UC_ARM_REG_R0)))
    watch(0x08115040, lambda *_: cv.append(bytes(uc.mem_read(E + 0x2EB4, 31 * 4))))
    params = [rig.u32(P + 0x6074 + 4 * i) for i in range(171)]
    f32 = lambda v: struct.pack('<f', v)

    def rewind(enabled):
        m.restore(snap)
        for addr, new, old in sites:
            uc.mem_write(addr, new if enabled else old)
        uc.ctl_flush_tb()
        calls.clear()
        setters.clear()
        cv.clear()
        rig.starts.clear()
        rig.trace.clear()

    # Real second keyboard note with positive velocity, replay, gate and DSP.
    frames = []
    for enabled in (False, True):
        rewind(enabled)
        m.press(36)
        m.settle(20, audio=1)
        start, = rig.starts
        frames.append(cv[start:start + 32])
        assert len(frames[-1]) == 32 and calls
        assert (len(calls) < 171) == enabled
    assert frames[0] == frames[1], 'first 32 frames, all 31 CV channels'

    slot, local = 9, 2
    idx = 9 * slot + local
    # The selected row is a no-op on a settled bank. Inject one dependency
    # at a time and require the patched binary to run the stock evaluator.
    cases = [('flat', [], False, False), ('changed bank', [(0x4268 + 4*idx, f32(1234))], True, False)]
    for layer in (0, 0x180C):
        for table in range(6):
            off = 0x3260 + 684*table + layer + 4*idx
            cases.append((f'layer {layer:#x} table {table}', [(off, f32(512))], True, False))
    for label, off, val in (('morph', 0x604C, f32(.5)), ('second layer', 0x600D, bytes([1])),
                            ('ramp', 0x5FD8, bytes([1])), ('normal note', 0x5FF1, bytes([0])),
                            ('nonfinite source', 0x6038, f32(float('nan')))):
        cases.append((label, [(off, val)], True, True))
    cases.append(('nonfinite secondary base', [(0x47C0 + 4*idx, f32(float('inf')))], True, False))

    cutoff = 9 * 9
    tracked = [(0x4268 + 4*cutoff, f32(20000)), (0x3D10 + 4*cutoff, f32(8192)),
               (0x6044, f32(1)), (0x6004, f32(0))]
    for label, note, lock in (('A3', 57, 0), ('A4', 69, 0), ('A4 locked', 69, 2048)):
        cases.append((label, tracked + [(0x5FCC, f32(note)), (0x3FBC + 4*cutoff, f32(lock))],
                      False, False))
    tracked_values = {}
    for label, changes, expect_full, expect_all in cases:
        results = []
        for enabled in (False, True):
            rewind(enabled)
            for off, val in changes:
                uc.mem_write(P + off, val)
            # Same note, velocity and audio interrupt boundaries in both arms.
            m.call_preserving(0x0811612C, P, 0, s0=0x3F000000)
            at_return = (list(setters), bytes(uc.mem_read(P + 0x6320, 0x404)),
                         tuple(bytes(uc.mem_read(a + 12, 20)) for a in params))
            for _ in range(4):       # eight CV samples per EXTI2 interrupt
                assert m.inject(sysemu.VEC_EXTI2)
            results.append((at_return, list(cv)))
            assert len(cv) == 32 and len(set(calls)) == len(calls), (label, len(cv), len(calls))
            if not enabled:
                assert len(calls) == 171
            else:
                assert ((slot, local) in calls) == expect_full, (label, calls)
                assert (len(calls) == 171) == expect_all
                assert (0, 0) in calls and all((s, 5) in calls for s in range(19))
                if label in ('A3', 'A4', 'A4 locked'):
                    assert (9, 0) in calls
                    tracked_values[label], = struct.unpack_from('<f', at_return[2][cutoff])
        assert results[0] == results[1], label
    assert tracked_values['A3'] < tracked_values['A4'], tracked_values
    assert tracked_values['A4 locked'] - tracked_values['A4'] == 2048 / 65536
    assert not m.errors
    print(f'PASS: first keyboard attack frames and {len(cases)} differential note walks')


if __name__ == '__main__':
    main()
