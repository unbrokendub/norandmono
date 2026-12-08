#!/usr/bin/env python3
"""Compare the leveled Sample Pack against two archived ARM images."""
import argparse
from pathlib import Path
import struct

from test_generator_balance import Generator, T, symbol


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('original_pack', type=Path, help='Sample Pack before loudness correction')
    parser.add_argument('standard', type=Path, help='reference Standard with the p75 gain policy')
    parser.add_argument('leveled_pack', type=Path, help='Sample Pack with loudness correction')
    args = parser.parse_args()
    old, reference, new = (Generator(d) for d in (args.original_pack, args.standard, args.leveled_pack))
    level = symbol(args.standard / 'np_patch.elf', '::leveled(')
    patch = struct.Struct('<171H')
    scenes = [{}, dict(note=36, scale=0xAB5, root=2, bpm=90),
              dict(note=84, scale=0x5AD, root=9, bpm=180, degree=1,
                   kit=(-12, 8, 24, 30, 13, 45000, 60000, 40))]
    changed = set()
    raised = lowered = total = 0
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
                assert new.pre_level == before, ('changed before gain', case)

                # Apply Standard's shipped algorithm to the old pack's final,
                # transposed knobs. All 171 words must match the new image.
                reference.uc.mem_write(reference.PATCH, patch.pack(*before))
                reference.m.call(level, reference.PATCH, recipe)
                assert reference.uc.reg_read(T.UC_ARM_REG_PC) == T.STOP
                expected = patch.unpack(reference.uc.mem_read(reference.PATCH, patch.size))
                assert expected == after, ('gain mismatch', case)
                delta = {i for i in range(len(after)) if before[i] != after[i]}
                assert delta <= {17*9, 17*9+1, 17*9+4}, case
                if delta:
                    changed.add(recipe)
                raised += after[17*9] > before[17*9]
                lowered += after[17*9] < before[17*9]
                total += 1
    assert len(changed) == 54 and raised and lowered
    print(f'{total} paired ARM draws, {len(changed)} recipes; exact Standard correction; '
          f'base Volume up {raised}, down {lowered}, equal {total-raised-lowered}')


if __name__ == '__main__':
    main()
