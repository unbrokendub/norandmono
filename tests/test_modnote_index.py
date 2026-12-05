#!/usr/bin/env python3
"""Compare the active Mod Note index with independent serialized keys in stock list order."""
import struct

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R1, UC_ARM_REG_R2

from test_sync_load import Rig, u32, MGR, P

INDEX = 0x2000E400 + 0x2840
REPLAY = 0x081209F4
EVAL = 0x08116D9C
PARAM = 0x08164274


def main():
    rig = Rig()
    m, uc = rig.m, rig.uc
    seen = []
    current_layer = 0

    def applied(u, *_):
        slot, local = u.reg_read(UC_ARM_REG_R1), u.reg_read(UC_ARM_REG_R2)
        bank = P + 0x4268 + current_layer * 0x180C
        raw, = struct.unpack('<f', u.mem_read(bank + 4 * (9 * slot + local), 4))
        seen.append((slot, local, int(raw)))

    def records(note):
        node = u32(uc, MGR + 0x1BC)
        result = []
        while node:
            node, n, kind, slot, local, raw = struct.unpack('<IBBBBH', uc.mem_read(node, 10))
            if n == note and kind == 7 and slot < 19 and local < 9:
                result.append((slot, local, raw))
        return result

    def compare(note, layer=0):
        nonlocal current_layer
        current_layer = layer
        m.run_unmasked()
        expected = records(note)
        if note < 40 and u32(uc, INDEX) == 0:
            length = uc.mem_read(INDEX + 4 + note, 1)[0]
            row = INDEX + 44 + 2 * 171 * note
            offsets = struct.unpack('<%dH' % length, uc.mem_read(row, 2 * length)) if length else ()
            indexed = [struct.unpack('<BBH', uc.mem_read(0x30000000 + 4 * offset + 6, 4))
                       for offset in offsets]
            assert indexed == expected, (note, indexed, expected)
        restore = uc.mem_read(P + 0x6034 + layer, 1)[0]
        r2 = uc.reg_read(UC_ARM_REG_R2)
        uc.reg_write(UC_ARM_REG_R2, layer)
        seen.clear()
        m.call_preserving(REPLAY, MGR, note)
        uc.reg_write(UC_ARM_REG_R2, r2)
        assert seen == ([] if restore else expected), (note, restore, seen, expected)

    def edit(note, slot, local, raw):
        m.submit_event(PARAM, struct.pack('<HBBBxH', 0, note, slot, local, raw))
        m.settle(5)

    uc.hook_add(UC_HOOK_CODE, applied, begin=EVAL, end=EVAL)
    uc.ctl_flush_tb()
    # Multiple rehashes, interleaved insertion, and both layers.
    for slot in range(12):
        for note in (0, 3, 10, 17, 24, 39):
            edit(note, slot, 1, 200 + note + slot)
    for note in (0, 17, 39):
        compare(note)
        compare(note, 1)
    assert u32(uc, INDEX) == 0
    assert list(uc.mem_read(INDEX + 4, 40))[17] == 12
    compare(9)                         # empty instrument
    compare(40)                        # stock temporary instrument
    # Invalidate during a partially completed rebuild. Free exactly the
    # cursor node (which could immediately be reused by the allocator).
    snapshot = m.snapshot()
    key = m.call_preserving(0x081591D4, 4)
    uc.mem_write(key, bytes((17, 7, 18, 8)))
    value = m.call_preserving(0x0812C494, MGR + 0x1B4, key)
    uc.mem_write(value, struct.pack('<H', 4321))
    assert u32(uc, INDEX) == INDEX
    compare(17)                        # freshly inserted, before any rebuild
    service = u32(uc, 0x08175200 + 0xA4)
    m.call_preserving(service)
    cursor = u32(uc, INDEX)
    assert 0x30000000 <= cursor < 0x30040000, hex(cursor)
    m.call_preserving(0x0811E8C8, MGR + 0x1B4, cursor)
    assert u32(uc, INDEX) == INDEX
    compare(17)
    m.settle(20)
    compare(17)
    m.restore(snapshot)
    rig.save()
    saved = records(17)
    edit(17, 3, 1, 999)                # in-place replacement
    edit(17, 5, 1, 0x8000)             # stock default erases the key
    edit(17, 14, 1, 333)               # same count, different key
    compare(17)
    assert set(records(17)) != set(saved) and len(records(17)) == len(saved)
    rig.load()
    m.settle(300)
    assert set(records(17)) == set(saved) and not rig.of('fail')
    compare(17)
    assert u32(uc, INDEX) == 0 and not m.errors
    print('PASS: edits, erase and same-count insert, both layers, save/reload and stock replay order')


if __name__ == '__main__':
    main()
