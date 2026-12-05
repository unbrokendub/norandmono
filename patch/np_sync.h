#pragma once
#include <stdint.h>

namespace np_sync {
/* One cycle in MIDI clocks (24 per quarter), in Rate knob order:
 * 1/1.  1/1  1/2.  1/2  1/4.  1/4  1/8.  1/4T  1/8  1/8T  1/16  1/32 */
constexpr uint8_t periods[] = {144, 96, 72, 48, 36, 24, 18, 16, 12, 8, 6, 3};
constexpr unsigned count = sizeof(periods) / sizeof(periods[0]);

/* Recipe periods are constants. Fail the build if a duration disappears. */
constexpr unsigned index_of(unsigned pulses)
{
    for (unsigned i = 0; i < count; ++i)
        if (periods[i] == pulses)
            return i;
    return count;
}

template<unsigned Pulses>
constexpr uint16_t knob_center()
{
    constexpr unsigned i = index_of(Pulses);
    static_assert(i < count && Pulses > 0, "missing generator sync division");
    return (2u * i + 1u) * 65536u / (2u * count);
}
} // namespace np_sync
