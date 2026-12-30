#!/usr/bin/env python3
"""Compare the leveled Sample Pack against two archived ARM images."""
import argparse
from pathlib import Path
import struct

from test_generator_balance import Generator, T, symbol


def active_wavetable_slots(params):
    slots = set()
    for slot in range(19):
        _, depth, _, _, env_depth, _, wave, _, dest = params[slot*9:(slot+1)*9]
        if wave >= 5 and (depth != 32768 or (dest == 1 and env_depth != 32768)):
            slots.add(slot)
    return slots


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('original_pack', type=Path, help='Sample Pack before loudness correction')
    parser.add_argument('standard', type=Path, help='reference Standard with the p75 gain policy')
    parser.add_argument('leveled_pack', type=Path, help='Sample Pack with loudness correction')
    parser.add_argument('--extra-waves', action='store_true', help='check p88 wave selection too')
    args = parser.parse_args()
    old, reference, new = (Generator(d) for d in (args.original_pack, args.standard, args.leveled_pack))
    level = symbol(args.standard / 'np_patch.elf', '::leveled(')
    patch = struct.Struct('<171H')
    scenes = [{}, dict(note=36, scale=0xAB5, root=2, bpm=90),
              dict(note=84, scale=0x5AD, root=9, bpm=180, degree=1,
                   kit=(-12, 8, 24, 30, 13, 45000, 60000, 40))]
    changed = set()
    raised = lowered = total = with_wavetable = 0
    for scene in scenes:
        # Set up a real Patch with its Gen and Context pointers in Standard.
        reference.generate(0, 1, **scene)
        for recipe in range(54):
            for draw in range(32):
                seed = ((draw + 1) * 0x9E3779B9 + recipe * 19031) & 0xFFFFFFFF
                before, rng_before = old.generate(recipe, seed, **scene)
                after, rng_after = new.generate(recipe, seed, **scene)
                case = (recipe, seed, scene)
                assert rng_before == rng_after, case
                pre = new.pre_level
                assert pre is not None, case
                active = active_wavetable_slots(pre)
                wave_changes = {i for i in range(len(pre)) if pre[i] != before[i]}
                if wave_changes:
                    assert args.extra_waves and len(wave_changes) == 1, case
                    i, = wave_changes
                    slot, local = divmod(i, 9)
                    assert local == 6 and slot != 17 and before[i] <= 1 and 5 <= pre[i] < 18, case
                    assert all(w < 5 for w in before[6::9]), case
                    assert pre[slot*9+7] >= 2 or slot not in (0, 1, 4, 5), case
                    assert active == {slot}, case
                with_wavetable += bool(active)

                # Standard must reproduce the measured gains even when the
                # only other change is a new shape on an active route.
                reference.uc.mem_write(reference.PATCH, patch.pack(*before))
                reference.m.call(level, reference.PATCH, recipe)
                assert reference.uc.reg_read(T.UC_ARM_REG_PC) == T.STOP
                expected = patch.unpack(reference.uc.mem_read(reference.PATCH, patch.size))
                expected = list(expected)
                for i in wave_changes:
                    expected[i] = pre[i]
                assert tuple(expected) == after, ('gain mismatch', case)
                delta = {i for i in range(len(after)) if pre[i] != after[i]}
                assert delta <= {17*9, 17*9+1, 17*9+4}, case
                if delta:
                    changed.add(recipe)
                raised += after[17*9] > before[17*9]
                lowered += after[17*9] < before[17*9]
                total += 1
    assert len(changed) == 54 and raised and lowered
    if args.extra_waves:
        fraction = with_wavetable / total
        assert 0.28 <= fraction <= 0.32, fraction
        print(f'{fraction:.2%} of generated sounds use at least one active wavetable')
    print(f'{total} paired ARM draws, {len(changed)} recipes; exact Standard correction; '
          f'base Volume up {raised}, down {lowered}, equal {total-raised-lowered}')


if __name__ == '__main__':
    main()
