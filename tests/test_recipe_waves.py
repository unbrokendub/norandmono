"""Verify the wave IDs on active slots of patches made by the ARM generator.

Pass one or more build directories containing firmware-patched.bin and np_patch.elf.
"""
import sys
from collections import Counter, defaultdict

from test_generator_balance import Generator


def check(directory):
    generator = Generator(directory)
    waves = Counter()
    routes = defaultdict(set)
    for instrument in range(54):
        for draw in range(64):
            seed = ((draw + 1) * 0x9E3779B9 + instrument * 19031) & 0xFFFFFFFF
            params, _ = generator.generate(instrument, seed)
            for slot in range(19):
                _, depth, _, _, env_depth, _, wave, mode, dest = params[slot * 9:(slot + 1) * 9]
                assert 0 <= wave < 18, (instrument, slot, wave)
                if depth == 0x8000 and (dest != 1 or env_depth == 0x8000):
                    continue
                waves[wave] += 1
                routes[instrument, slot, mode].add(wave)

    def selected(instrument, slots, modes):
        return set().union(*(routes[instrument, slot, mode] for slot in slots for mode in modes))

    assert set(waves) == set(range(18)), waves
    assert {8, 13} <= selected(27, [4], [3])                 # FM E-Piano: VCO2 pitch
    assert {6, 17} <= selected(33, [0, 4], [3])              # Metal Perc: pitch operators
    assert {5, 9, 12} <= selected(22, [9], [2, 3])           # Growl: filter FM
    assert {8, 10, 11} <= selected(21, [9, 11, 2, 10], [1])  # Wobble: synced contours
    assert {7, 14, 15, 16} <= selected(15, range(19), range(4))  # Glitch
    print(f'{directory}: 54 x 64 patches, all 13 added waves on active modulation routes')


if __name__ == '__main__':
    for directory in sys.argv[1:] or ['build']:
        check(directory)
