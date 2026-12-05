"""Feed timed bytes to the production USART vector and drain real MIDI queues.
The harness simulates peripherals and the timer clock frequency. The MIDI
parser, F8 handler, slot walkers, sequencer and QSPI read execute as built.
"""
import struct
import sys

from sysemu import Mono, VEC_USART1, DWT_CYCCNT
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3

T = 0x2000AF78
M = 0x2000B8E0
D = 0x2000E400
CORE = 400_000_000


class ClockBench(Mono):
    stamp = None

    def on_read_cyccnt(self, uc, access, addr, size, value, data):
        if self.stamp is None:
            super().on_read_cyccnt(uc, access, addr, size, value, data)
        else:
            uc.mem_write(DWT_CYCCNT, struct.pack('<I', self.stamp & 0xFFFFFFFF))

    def put(self, a, value):
        self.uc.mem_write(a, struct.pack('<I', value))

    def word(self, a):
        return struct.unpack('<I', self.uc.mem_read(a, 4))[0]

    def flt(self, a):
        return struct.unpack('<f', self.uc.mem_read(a, 4))[0]

    def receive(self, byte, when):
        self.stamp = when
        self.put(0x4001101C, 32)
        self.put(0x40011024, byte)
        assert self.inject(VEC_USART1)

    def pump(self, when):
        self.stamp = when
        self.call_preserving(0x0811A7A0, M)
        self.call_preserving(0x0811B700, M)


def check_image(image):
    m = ClockBench(image)
    m.boot(limit=3_000_000_000)
    assert not m.errors
    m.factory_defaults()
    m.rules.pop(0x4001101C, None)   # release the boot-time UART ready/status override
    uc = m.uc
    assert m.word(D + 0x48)
    uc.mem_write(T + 0x74, b'\x02')
    for off, initial in ((0xA10, 510), (0xA14, 510), (0x400, 254), (0x404, 254)):
        m.put(M + off, initial)
    owner = m.word(m.word(0x200047F0 + 0x6074) + 8)
    uc.mem_write(owner + 0x10C, b'\x01')
    uc.mem_write(owner + 0x184, struct.pack('<f', 1.0))  # 1/32 = 3 F8
    phase_positions = []
    uc.hook_add(UC_HOOK_CODE, lambda u, *_: phase_positions.append(u.reg_read(UC_ARM_REG_R1)),
                begin=0x08116CD4, end=0x08116CD4)
    start = 0xFF000000  # wraps CYCCNT during the queues' first burst
    period = CORE * 60 / (121 * 24)
    tick = lambda i: start + round(i * period)
    m.receive(0xFA, start - 300000)
    m.receive(0xF8, start)
    m.pump(start)
    assert uc.mem_read(T + 0x6C, 1) == b'\x01', 'Start via DIN'
    for i in range(1, 4):
        m.receive(0xF8, tick(i))
    delay = 1_600_000  # 4 ms
    m.pump(tick(3) + delay)
    bpm = m.flt(T) * 60 / 1024
    assert abs(bpm - 121) < 0.0001, bpm
    assert phase_positions[-4:] == [0, 42, 85, 128], phase_positions
    phase = m.flt(owner + 0x34)
    assert abs(phase - (-0.5 + delay / period / 3)) < 0.0001, phase
    expected = 128 + delay / CORE * (121 * 1024 / 60)
    assert m.word(T + 0x10) == int(expected) + 1
    assert abs(m.word(0x40000C24)/m.word(T + 0x78) - (expected % 1)) < .0001
    for i in range(4, 25):
        m.receive(0xF8, tick(i))
        m.pump(tick(i) + (i % 5) * 150000)
    assert abs(m.flt(T)*60/1024 - 121) < .0001
    print('DIN 121 BPM, 3 queued F8, cycle counter and both FIFOs wrapped: %.6f BPM; late 1/32 phase %.5f' % (bpm, phase))

    # Prepare a real queued read with the same completion as a playing UI
    # selection. Keep the queue front while ticking DIN between passes.
    frame_reads = []
    # Give each chunk its own signature: repeated or skipped chunks must fail.
    payload = b''.join(struct.pack('<I', off) * 256 for off in range(512))
    uc.mem_write(0x90000000 + 2 * len(payload), payload)
    def record_read(u, *_):
        n = u.reg_read(UC_ARM_REG_R3)
        frame_reads.append((u.reg_read(UC_ARM_REG_R1), u.reg_read(UC_ARM_REG_R2), n))
    # Read vfn comes from the actual driver; obtain it through the slot queue.
    q = m.call_preserving(0x08109614)
    driver = m.call_preserving(0x0810977C, q, 8) + 8
    vf = m.word(m.word(driver) + 16) & ~1
    uc.hook_add(UC_HOOK_CODE, record_read, begin=vf, end=vf)
    mgr = m.call_preserving(0x0811F854)
    uc.mem_write(D + 0x1BF8, bytes((1, 0, 0, 0)))
    m.call_preserving(0x0811F8DC, mgr, 2)
    assert m.qspi_queue_len() == 1
    i = 25
    for k in range(520):
        if not m.qspi_queue_len():
            break
        m.call_preserving(0x0810E2C4, driver)
        if k % 16 == 0:
            m.receive(0xF8, tick(i))
            m.pump(tick(i))
            m.call_preserving(0x08119270, T)  # real step worker, between reads
            i += 1
    assert m.qspi_queue_len() == 0
    assert frame_reads == [(2*524288 + o, 0x24000000 + o, 1024) for o in range(0, 524288, 1024)], (len(frame_reads), frame_reads[:2])
    assert bytes(uc.mem_read(0x24000000, len(payload))) == payload
    assert bytes(uc.mem_read(D + 0x1BF8, 3)) == bytes((1,1,0)), 'completion exactly once'
    assert abs(m.flt(T) * 60 / 1024 - 121) < .0001
    assert not m.errors
    print('512 x 1024-byte reads through the real coroutine, MIDI/step service between chunks, one completion')
    # Stock Stop and Continue arrive in the same FIFO as clocks; a clock
    # after Stop must not restart playback. USB selection ignores DIN.
    previous = tick(i - 1)
    for n in range(1, 5):
        edge = previous + round(n * CORE * 60 / (87.5 * 24))
        m.receive(0xF8, edge)
        m.pump(edge + n * 350000)
    assert abs(m.flt(T)*60/1024 - 87.5) < .0001
    print('Tempo change from 121 to 87.5 BPM settled within four incoming intervals')
    when = edge + 15_000_000
    m.receive(0xFC, when - 400000)
    m.receive(0xF8, when)
    m.pump(when)
    assert uc.mem_read(T + 0x6C, 1) == b'\0'
    m.receive(0xFB, when + 500000)
    m.pump(when + 500000)
    assert uc.mem_read(T + 0x6C, 1) == b'\1'
    uc.mem_write(T + 0x74, b'\1')
    pos = bytes(uc.mem_read(T + 0x18, 8))
    m.receive(0xF8, when + 8000000)
    m.pump(when + 8000000)
    assert bytes(uc.mem_read(T + 0x18, 8)) == pos
    # Deliver a real USB-MIDI packet via the OTG callback site's target.
    # USB should still take the stock F8 estimator branch.
    usb_hits = []
    uc.hook_add(UC_HOOK_CODE, lambda *args: usb_hits.append(True),
                begin=0x08118B00, end=0x08118B00)
    buf = 0x30030000
    uc.mem_write(buf, bytes((15, 248, 0, 0)))
    m.call_preserving(m.word(0x08175200 + 0x19C), buf, 4)
    sysobj = m.call_preserving(0x08109614)
    usb = m.call_preserving(0x0810977C, sysobj, 7)
    m.call_preserving(0x081102B4, usb)
    m.call_preserving(0x0811B700, M)
    assert len(usb_hits) == 1, usb_hits
    print('DIN Stop/Continue ordering and USB clock source isolation confirmed')



def check_main_playback(image):
    """The uninterrupted stock main loop dispatches both F8 and step events."""
    m = ClockBench(image)
    m.boot(limit=3_000_000_000)
    assert not m.errors
    m.factory_defaults()
    m.rules.pop(0x4001101C, None)
    # Program consecutive steps from the front panel before starting DIN.
    for step in range(1, 10):
        m.tap(34 if step % 2 else 38)
        m.settle(15)
        m.tap(step + 3)
        m.settle(15)
    m.run_unmasked()
    uc = m.uc
    uc.mem_write(T + 0x74, b'\x02')
    start = 10_000_000
    quarter = CORE * 60 / 121
    notes, reads = [], []
    def note(u, *_):
        notes.append((m.stamp, round(m.flt(0x200047F0 + 0x5FCC))))
    def read(u, *_):
        reads.append(m.stamp)
    uc.hook_add(UC_HOOK_CODE, note, begin=0x081173C0, end=0x081173C0)
    uc.hook_add(UC_HOOK_CODE, read, begin=0x08103E9C, end=0x08103E9C)
    m.receive(0xFA, start - 300000)
    i = 0
    for k in range(4100):   # just over two quarters, before project replay
        now = start + 100000 * k
        if start + round(i * quarter / 24) <= now:
            m.run_unmasked()
            m.receive(0xF8, start + round(i * quarter / 24))
            i += 1
        m.stamp = now
        if k == 400:
            m.call_preserving(m.word(0x08175200 + 0x1D8), 0x2000C68C, 0)
        m.step(main_instr=6000)  # load: limit foreground work per 250 us
    assert len(reads) == 512, len(reads)
    assert len(notes) >= 8 and [n for _, n in notes[:8]] == [60,64]*4, notes
    assert any(reads[0] < ts < reads[-1] for ts, _ in notes), (reads[0], reads[-1], notes)
    # Estimated delivery time has the harness's 0.25 ms slice resolution.
    offsets = [(ts - start - j*quarter/4)/CORE*1000 for j,(ts, _) in enumerate(notes[:8])]
    assert max(map(abs, offsets)) < 3, offsets
    print('Main-loop playback at 121 BPM, consecutive C/E steps across a full project read; offsets (simulated ms)', [round(n,2) for n in offsets])


if __name__ == '__main__':
    image = sys.argv[1] if len(sys.argv) > 1 else 'build/firmware-patched.bin'
    check_image(image)
    check_main_playback(image)
