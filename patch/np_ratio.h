#pragma once

// Two banks of 64 keep their saved-rate positions. Index 128 uses the
// bottom half of the first bin; index 0 still includes its old centre.
#define NP_RATIO_BINS 128
#define NP_RATIO_COUNT (NP_RATIO_BINS + 1)
#ifndef __ASSEMBLER__
extern "C" unsigned np_ratio_index(float rate);
namespace np_ratio {
constexpr unsigned eighth = NP_RATIO_BINS;
}
#endif
