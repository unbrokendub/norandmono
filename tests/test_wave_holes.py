"""Verify the additional p83 flash spans against the three stock X-Mod evaluators."""
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
from capstone.arm import ARM_CC_AL, ARM_OP_IMM, ARM_OP_MEM, ARM_REG_PC

BASE = 0x08100000
# The H4 splice sites and their original post-render continuations.
DISPATCH = {0x0811C6E0: 0x0811C714, 0x0811C892: 0x0811C8C6,
            0x081112F8: 0x0811132C, 0x08111508: 0x0811153C,
            0x08110B18: 0x08110B4C, 0x08110D34: 0x08110D68}


def evaluator_bytes(stock, bypass):
    """Walk both sides of every branch, including data read by reachable instructions."""
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    md.detail = True

    def instruction(pc):
        return next(md.disasm(stock[pc - BASE:pc - BASE + 4], pc, count=1))

    pending = [0x0811C464, 0x0811108C, 0x08110894]
    starts, code, data = set(), set(), set()
    while pending:
        pc = pending.pop()
        if pc in starts:
            continue
        starts.add(pc)
        if bypass and pc in DISPATCH:
            pending.append(DISPATCH[pc])
            continue
        ins = instruction(pc)
        end = pc + ins.size
        code.update(range(pc, end))
        if ins.mnemonic in ('tbb', 'tbh'):
            cmp = next(ins for offset in (6, 4) for ins in [instruction(pc - offset)]
                       if ins.mnemonic == 'cmp' and ins.operands[-1].type == ARM_OP_IMM)
            width = 1 if ins.mnemonic == 'tbb' else 2
            for i in range(cmp.operands[-1].imm + 1):
                pos = end + i * width
                data.update(range(pos, pos + width))
                offset = int.from_bytes(stock[pos - BASE:pos - BASE + width], 'little')
                pending.append(end + 2 * offset)
            continue
        for op in ins.operands:
            if op.type == ARM_OP_MEM and op.mem.base == ARM_REG_PC:
                target = ((pc + 4) & ~3) + op.mem.disp
                width = 8 if ins.mnemonic == 'ldrd' or ins.op_str.startswith('d') else 4
                data.update(range(target, target + width))
        if ins.mnemonic.startswith('b') and ins.mnemonic not in ('bic', 'bl', 'blx'):
            assert ins.operands[0].type == ARM_OP_IMM, (hex(pc), ins.mnemonic)
            pending.append(ins.operands[0].imm)
            if ins.cc == ARM_CC_AL:
                continue
        if ins.mnemonic in ('cbz', 'cbnz'):
            pending.append(ins.operands[-1].imm)
        if 'pc}' not in ins.op_str:
            pending.append(end)
    return code, data


def check_wave_holes(stock, holes):
    old_code, _ = evaluator_bytes(stock, False)
    live_code, live_data = evaluator_bytes(stock, True)
    safe = old_code - live_code - live_data
    expanded = set()
    for entry in holes:
        if entry['what'].endswith('bypassed waveform arms'):
            span = set(range(entry['base'], entry['end']))
            assert span <= safe, ('live or unclassified stock bytes', hex(min(span - safe)))
            expanded.add(entry['base'])
    return expanded
