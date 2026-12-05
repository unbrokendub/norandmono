"""PL: play across an actual QSPI project change using uninterrupted DIN clock.
The main budget per 250 us is deliberately small. Times are emulator times.
"""
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R1
from sysemu import QSPI_MEM, UI
from test_modnote_ui import booted
from test_din_slave import ClockBench, CORE, T
from test_sync_load import MGR, SEQ, P, D_PLOAD, Rig

SLOT = 0x80000
STORE = 0x24000000
REPLAY = 0x08124054
READ_JOURNAL = 0x08123CC0
NOTE = 0x081173C0


def slot_template(image, mod_note=False):
    m = booted(image)
    m.enable_qspi_async()
    if mod_note and m.uc.mem_read(UI + 0x84, 1)[0] != 2:
        m.press(28); m.settle(30); m.press(29); m.settle(30)
        m.release(28); m.settle(30); m.release(29); m.settle(60)
    m.tap(36)  # D key on step 1 in the incoming pattern
    m.settle(15)
    m.tap(4)
    m.settle(15)
    Rig.save(SimpleNamespace(m=m))
    return bytes(m.uc.mem_read(QSPI_MEM, SLOT))


def project(template, count, extra=b'', only_note=None):
    first = struct.unpack_from('<I', template)[0]
    data = bytearray(template[256:256 + first])
    assert data[0] == 254 and data[1::3] == b'\x0a' * 14
    assert data[13:16] == bytes((10, 4, 0))
    data[15] = 2  # both projects select DIN; changing clock source stops the stock transport
    records = {}
    locals_per_slot = 9 if count > 4320 else 6
    slots = 19 if locals_per_slot == 9 else 18
    for i in range(count):
        note, j = divmod(i, slots * locals_per_slot)
        if only_note is not None and note != only_note:
            continue
        slot, local = divmod(j, locals_per_slot)
        value = 31000 + i % 1700 if local < 6 else (1 + i % 3 if local < 8 else 1)
        data.extend(struct.pack('<BBBBH', 13, note, slot, local, value))
        records[(note, 7, slot, local)] = value
    data.extend(extra)
    # This fixture has only pattern zero. Empty pattern directory entries
    # are zero, as on disk; no hooks repair the header during any replay.
    head = struct.pack('<64I', len(data), *([0] * 63))
    assert template[256 + first:256 + first + 2] == bytes((11, 0))
    return (head + data + template[256 + first:])[:SLOT], records


def add_patterns(payload, patterns, varied=False):
    # The stock serializer writes the D note, then a trailing SOF/EOF.
    # Build directory entries for the other patterns using the same wire
    # layouts. Include all five PSeq types and patch data in each section.
    head = list(struct.unpack_from('<64I', payload))
    start = head[0] + 256
    end = payload.index(bytes((254, 9)), start)
    assert payload[end-16] == 23
    note = payload[end-16:end]
    base_lock = payload[start+4:start+13]
    assert base_lock[0] == 12
    data = bytearray(payload[256:end])
    for pattern in patterns:
        if pattern:
            head[pattern] = len(data)
            data.extend((11, pattern, 0, 16))
        for slot in range(19):
            record = bytearray(base_lock)
            record[1], record[3] = pattern, slot
            data.extend(record)
        for step in range(64):
            for event_id, width in ((23,16), (24,12), (25,10), (26,8), (27,8)):
                record = bytearray(note if event_id == 23 else bytes(width))
                record[0], record[3], record[4] = event_id, step, pattern
                if varied:
                    if event_id == 23:
                        record[12:14] = struct.pack('<H', 0x3000 + 17*step)
                        record[14:16] = bytes((step % 40, step & 1))
                    else:
                        record[5:8] = bytes((step % 19, step % 5, step & 1))
                        if event_id in (24, 25):
                            record[8:10] = struct.pack('<H', 30000 + step)
                data.extend(record)
    data.extend((254, 9))
    return (struct.pack('<64I', *head) + data).ljust(SLOT, bytes((255,)))


def map_values(m):
    node = m.word(MGR + 0x1BC)
    result = []
    while node:
        key = tuple(m.uc.mem_read(node + 4, 4))
        result.append((key, struct.unpack('<H', m.uc.mem_read(node + 8, 2))[0]))
        node = m.word(node)
        assert len(result) <= 16384, 'loop in the project map'
    assert len(result) == m.word(MGR + 0x1C0)
    return result


def sequence_lists(m):
    # The stock time buckets own an adjusted interface pointer. Compare all
    # semantic fields in order; the factory leaves ABI padding uninitialised.
    tracks = []
    for layer in (0, 1):
        steps = []
        for i in range(64):
            bucket = SEQ + layer * 0x63C + 0x8C + 0x300 + 12*i
            node = m.word(bucket)
            for _ in range(m.word(bucket + 8)):
                interface = m.word(node + 16)
                kind, rem = divmod(m.word(interface)-0x081642C0, 0x34)
                assert not rem and 0 <= kind < 5
                data = bytes(m.uc.mem_read(interface+4, (12, 8, 6, 4, 4)[kind]))
                if kind == 0:
                    data = data[:11] + bytes((data[11] & 1,))  # final flag shares its byte with padding
                if kind == 1:
                    data = data[:5] + data[6:]  # before the halfword
                steps.append((i, kind, bytes(m.uc.mem_read(node+8, 5)), data))
                node = m.word(node)
            assert node == bucket
        tracks.append(steps)
    assert all(len(t) >= 70 and len({s[1] for s in t}) == 5 for t in tracks)
    return tracks


def rig(image):
    m = ClockBench(image)
    m.restore(booted(image).snapshot())
    m.factory_defaults()
    m.rules.pop(0x4001101C, None)
    return m


def play(image, template, incoming, old, patterns=(), mod_note=False, only_note=None, cv=False):
    m = rig(image)
    data, records = project(template, incoming, only_note=only_note)
    if mod_note:
        saved = slot_template(image, mod_note=True)
        end = saved.index(bytes((254, 9)), 256)
        step = saved[end-16:end]
        assert step[0] == 23 and step[14] == 17
        end = data.index(bytes((254, 9)), 256 + struct.unpack_from('<I', data)[0])
        data = data[:end-16] + step + data[end:]
    if patterns:
        data = add_patterns(data, patterns)
    if old:
        m.uc.mem_write(STORE, project(template, old)[0])
        m.call_preserving(REPLAY, MGR, count=100000000)
        m.settle(30)
        m.tap(4)  # remove the saved D before programming the outgoing pattern
        m.settle(15)
    for step in range(16):
        m.tap(34 if step < 15 else 45)  # C ... B, then the new project's D
        m.settle(15)
        m.tap(4 + step)
        m.settle(15)
    m.uc.mem_write(QSPI_MEM + SLOT, data)
    m.run_unmasked()
    m.uc.mem_write(T + 0x74, b'\x02')
    start = 10_000_000
    quarter = CORE / 3  # 180 BPM
    notes, requests, instruments, swaps, errors = [], [], [], [], []
    cv_samples = []
    if cv:
        boundary = start + 4*quarter
        def vca(u, *_):
            if m.stamp is None:
                return
            ms = (m.stamp - boundary) * 1000 / CORE
            if -15 < ms < 35:
                cv_samples.append((ms, m.flt(P + 0x44 + 0x2F2C)))
        m.uc.hook_add(UC_HOOK_CODE, vca, begin=0x08115040, end=0x08115040)
    def note_request(u, *_):
        event = m.word(u.reg_read(UC_ARM_REG_R1))
        if u.mem_read(event + 5, 1)[0] == 0 and u.mem_read(event + 15, 1)[0]:
            requests.append(m.stamp)
            instruments.append(tuple(u.mem_read(event + 16, 2)))
    m.uc.hook_add(UC_HOOK_CODE, note_request, begin=0x08117A44, end=0x08117A44)
    m.uc.hook_add(UC_HOOK_CODE, lambda *_: notes.append((m.stamp, round(m.flt(P + 0x5FCC)))),
                  begin=NOTE, end=NOTE)
    m.uc.hook_add(UC_HOOK_CODE, lambda *_: swaps.append(m.word(SEQ + 0x48)), begin=REPLAY, end=REPLAY)
    m.uc.hook_add(UC_HOOK_CODE, lambda u, *_: errors.append(u.reg_read(UC_ARM_REG_R1)),
                  begin=0x0814FA54, end=0x0814FA54)
    m.receive(0xFA, start - 300000)
    edge = 0
    for k in range(11200):
        now = start + k * 100000
        if start + round(edge * quarter / 24) <= now:
            m.run_unmasked()
            m.receive(0xF8, start + round(edge * quarter / 24))
            edge += 1
        m.stamp = now
        if k == 400:
            m.run_unmasked()
            m.call_preserving(m.word(0x08175200 + 0x1D8), MGR, 1)
        m.step(main_instr=6000, audio=int(cv))
    assert not errors and not m.errors, (errors, m.errors)
    state = bytes(m.uc.mem_read(D_PLOAD, 4))
    assert state == bytes((1, 1, 1, 0)), (state, swaps, m.word(MGR + 0x1C0), m.word(0x2000E47C))
    pitches = [n for _, n in notes]
    assert pitches[:16] == [60] * 15 + [71], pitches
    if mod_note:
        assert len(pitches) == 18 and pitches[16] == pitches[17] and instruments[16:] == [(17, 1)]*2, (pitches, instruments)
    else:
        assert pitches[16:] == [62, 62], pitches
    assert len(swaps) == 1, swaps
    assert dict((k, v) for k, v in map_values(m) if k[1] == 7) == records
    offsets = [(ts - start - step * quarter / 4) * 1000 / CORE
               for (ts, _), step in zip(notes, [*range(17), 32])]
    assert len(requests) == len(notes), (len(requests), len(notes))
    dispatch = (requests[16] - start - 4 * quarter) * 1000 / CORE
    print('%d -> %d records: last old B %+.2f ms, first new note request %+.2f ms, '
          'pitch %+.2f ms, next note %+.2f ms' %
          (old, len(records), offsets[15], dispatch, offsets[16], offsets[17]), flush=True)
    if cv:
        rises = [ms for ((_, prev), (ms, val)) in zip(cv_samples, cv_samples[1:]) if prev <= 1e-5 < val]
        assert len(rises) == 1 and 0 <= rises[0] < 60_000/(180*4), rises
        print('First rising VCA sample %+.2f ms from the downbeat.' % rises[0], flush=True)
    return dispatch, offsets


def check_timing(actual, empty, mod_note=False):
    # Time the sequencer request separately from applying an instrument.
    # A full 171-value Mod Note takes longer even on the sparse control.
    request, pitch = actual
    pulse = 60_000 / (180 * 24)
    assert max(map(abs, pitch[:16])) <= 3, pitch
    assert abs(request) <= 2 and abs(request - empty[0]) <= 2, (request, empty[0])
    if mod_note:
        assert abs(pitch[17] - empty[1][17]) <= 1, (pitch[17], empty[1][17])
        assert abs(pitch[16]) < pulse and abs(pitch[16] - empty[1][16]) < pulse / 4, (actual, empty)
    else:
        assert abs(pitch[17]) <= 3 and abs(pitch[16]) < pulse / 2, pitch
        assert abs(pitch[16] - empty[1][16]) <= 2, (actual, empty)



def phase_fence(image, template):
    m = rig(image)
    m.uc.mem_write(STORE, project(template, 0)[0])
    m.uc.mem_write(D_PLOAD, bytes((1, 1, 0, 0)))
    m.uc.mem_write(T + 0x6C, bytes((1,)))
    m.uc.mem_write(SEQ + 0x60, struct.pack('<H', 4096))
    service = m.word(0x08175200 + 0x1E0)
    def run(left, elapsed, expected):
        m.uc.mem_write(SEQ + 0x48, struct.pack('<I', 4096 - left))
        m.uc.mem_write(T + 0x0C, struct.pack('<II', 0xFFFFFFF0, (0xFFFFFFF0 + elapsed) & 0xFFFFFFFF))
        m.call_preserving(service, MGR)
        assert m.uc.mem_read(D_PLOAD + 2, 1)[0] == expected, (left, elapsed)
    run(12, 0, 0)    # read ready too close to the downbeat
    run(224, 33, 0)  # near-wrap tick counter; processing this backlog would miss the window
    run(224, 32, 1)
    print('Replay defers a late result and a pending clock backlog, including counter wrap.', flush=True)


def compatibility(image, template):
    # Compare against an independently executed stock parser/lookup. Its
    # bodies occupy cold randomizer holes in production; this run only loads.
    stock = Path('build/firmware.bin').read_bytes()
    extra = b''.join(struct.pack('<BBBBH', 13, *r) for r in (
        (0, 0, 1, 0x8000), (0, 0, 1, 6000), (1, 9, 0, 7000), (40, 9, 2, 41000)))
    payload, _ = project(template, 4320, extra)
    payload = add_patterns(payload, (0, 1, 2, 5, 37, 63), varied=True)
    def capture(reference):
        m = rig(image)
        if reference:
            for lo, hi in ((0x0811F67C, 0x0811F6C4), (READ_JOURNAL, 0x08123E60), (0x0812C494, 0x0812C528),
                           (0x081241B0, 0x08124206), (0x08124316, 0x08124356), (0x0812C3E6, 0x0812C3EA)):
                m.uc.mem_write(lo, stock[lo-0x08100000:hi-0x08100000])
            m.uc.ctl_flush_tb()
        # Exercise the actual coroutine that builds the interval directory,
        # then enter replay through the scheduler that owns that selection.
        driver = m.call_preserving(0x0810977C, m.call_preserving(0x08109614), 8) + 8
        m.uc.mem_write(T + 0x74, bytes((2,)))
        m.uc.mem_write(QSPI_MEM + SLOT, payload)
        states = []
        for run in (1, 2):
            m.uc.mem_write(D_PLOAD, bytes((run, run-1, run-1, 0)))
            m.call_preserving(0x0811F8DC, MGR, 1)
            for _ in range(520):
                if not m.qspi_queue_len():
                    break
                m.call_preserving(0x0810E2C4, driver)
            assert not m.qspi_queue_len() and bytes(m.uc.mem_read(D_PLOAD, 3)) == bytes((run, run, run-1))
            scan = 0x2000E400 + 0x6560
            assert m.word(scan + 4) == 1
            first, end, size = struct.unpack('<3I', m.uc.mem_read(scan + 8 + (2*63+1)*12, 12))
            assert end-first > 3*1024 and size == 8
            m.call_preserving(m.word(0x08175200 + 0x1E0), MGR, count=120000000)
            assert m.word(scan + 4) == 0 and not m.errors
            states.append((map_values(m), sequence_lists(m), bytes(m.uc.mem_read(MGR + 0x228, 0x524)),
                           bytes(m.uc.mem_read(MGR + 0x4C, 16)),
                           [bytes(m.uc.mem_read(P + 0x4268 + layer * 0x180C, 171 * 4)) for layer in (0, 1)]))
        return states
    assert capture(False) == capture(True), 'map order, directory, undo state or active layer differs'
    print('Two full restores match the stock reader, including duplicates, reset and temporary note 40.', flush=True)


if __name__ == '__main__':
    image = sys.argv[1] if len(sys.argv) > 1 else 'build/firmware-patched.bin'
    template = slot_template(image)
    if len(sys.argv) >= 4:
        incoming, old = map(int, sys.argv[2:4])
        actual = play(image, template, incoming, old, range(1, 64) if '--patterns' in sys.argv else (),
                      mod_note='--mod-note' in sys.argv, cv='--cv' in sys.argv)
        if '--baseline' not in sys.argv:
            mod = '--mod-note' in sys.argv
            # Keep both playing patterns: the morph track can dispatch events
            # even at zero morph. Only the unused parts of the slot vary.
            active = (1,) if '--patterns' in sys.argv else ()
            if mod:
                reference = play(image, template, incoming, 0, active, mod_note=True, only_note=17, cv='--cv' in sys.argv)
            else:
                reference = play(image, template, 0, 0, active, cv='--cv' in sys.argv) if incoming or old or active else actual
            if '--cv' in sys.argv:
                assert abs(actual[0]) <= 2 and abs(actual[0] - reference[0]) <= 2
            else:
                check_timing(actual, reference, mod)
    else:
        phase_fence(image, template)
        compatibility(image, template)
        empty = play(image, template, 0, 0)
        check_timing(empty, empty)
        for new, old in ((4320, 0), (6840, 6840), (0, 6840)):
            check_timing(play(image, template, new, old), empty)
