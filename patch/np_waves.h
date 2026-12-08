#pragma once
#define NP_WAVE_COUNT 18

#ifndef __ASSEMBLER__
#include <stdint.h>

// Single cycles from Adventure Kid (CC0), AKWF-FREE at 8de90bf94376670947369e69de0af6b9fbd19286.
// Each row retains the first 7, 3 or 1 Fourier harmonics of the original WAV, with its DC removed.
// Common gain across the three levels of each wave preserves the strength of its fundamental.
namespace np_waves {
// These numbers are persisted in local 6 of a project or a Mod Note.
enum Id : uint8_t {
    Voice = 5, FmMetal, ChipPulse, Organ, Clarinet, Cello, Pluck, Oboe,
    EPiano, Grain, Bitcrush, ChipLead, FifthHarmonic
};
constexpr unsigned first = Voice, count = NP_WAVE_COUNT - first;
static_assert(FifthHarmonic < NP_WAVE_COUNT);
using Wave = int8_t[3][32];
constexpr Wave legacy[] = {
    { // AKWF_hvoice_0002.wav
        {9, 87, 127, 94, 7, -76, -108, -80, -21, 40, 80, 86, 53, -9, -67, -86, -55, 4, 51, 64, 43, 2, -38, -60, -55, -26, 11, 32, 19, -21, -57, -50},
        {53, 50, 35, 13, -10, -27, -32, -25, -9, 9, 23, 29, 25, 12, -5, -19, -26, -23, -12, 3, 17, 22, 17, 3, -17, -36, -47, -45, -31, -7, 19, 41},
        {5, 6, 7, 8, 9, 9, 8, 8, 7, 6, 5, 3, 1, 0, -2, -4, -5, -6, -7, -8, -9, -9, -8, -8, -7, -6, -5, -3, -1, 0, 2, 4},
    },
    { // AKWF_fmsynth_0006.wav
        {-11, 83, 110, 90, 93, 110, 71, -27, -87, -50, 18, 27, -4, 10, 70, 80, -2, -98, -118, -90, -93, -120, -88, 12, 85, 62, 1, -8, 20, 2, -64, -84},
        {2, 49, 90, 114, 111, 84, 41, -4, -37, -48, -35, -5, 30, 55, 59, 37, -5, -57, -102, -127, -124, -95, -48, 2, 40, 56, 47, 18, -17, -44, -52, -35},
        {35, 40, 44, 46, 46, 45, 42, 37, 30, 23, 15, 6, -3, -12, -21, -29, -35, -40, -44, -46, -46, -45, -42, -37, -30, -23, -15, -6, 3, 12, 21, 29},
    },
    { // AKWF_vgame_0001.wav
        {-38, 8, 22, 17, 13, 15, 17, 16, 14, 15, 16, 16, 15, 16, 16, 15, 15, 16, 16, 15, 15, 16, 17, 14, 13, 18, 22, 4, -46, -104, -127, -97},
        {-55, -29, -3, 18, 31, 33, 27, 18, 9, 4, 5, 10, 18, 24, 26, 24, 17, 9, 4, 4, 9, 19, 28, 33, 30, 16, -6, -33, -58, -76, -82, -74},
        {-28, -25, -21, -16, -11, -6, 0, 6, 12, 17, 22, 25, 28, 30, 30, 30, 28, 25, 21, 16, 11, 6, 0, -6, -12, -17, -22, -25, -28, -30, -30, -30},
    },
};
// Real cosine and sine amplitudes of partials 1..7, in signed sample units.
// From the first seven bins of the 600-sample WAV, with common gain chosen
// so the largest of the 7/3/1-partial cycles peaks at 125 before rounding.
constexpr int8_t partials[][14] = {
    {53, 45, -47, 29, -7, -3, -7, -5, 2, 7, -3, -1, 0, 0}, // AKWF_eorgan_0003
    {-21, 63, 4, 2, 1, 57, 8, 2, 6, 5, 3, -6, 0, 4}, // AKWF_clarinett_0002
    {-15, 28, 62, 23, -2, 9, -47, -2, -5, -7, -1, -3, 6, 3}, // AKWF_cello_0002
    {-15, 91, 22, 1, 3, 11, -4, -1, -7, 13, 0, 2, -5, 20}, // AKWF_pluckalgo_0007
    {14, 8, 19, 24, -3, 15, 7, 15, -11, 33, -18, -1, -6, -2}, // AKWF_oboe_0002
    {8, 24, -37, 41, 33, -15, 22, -3, -32, -3, -5, -3, 15, 19}, // AKWF_epiano_0005
    {2, 95, 5, -2, 1, 2, -10, 4, 1, 1, -28, 7, 27, -4}, // AKWF_granular_0004
    {20, 9, 1, 21, 38, 1, 2, 54, -41, 2, -1, -20, -6, 0}, // AKWF_bitreduced_0006
    {-30, 94, 7, 14, -4, -4, 11, 29, -3, 6, -8, 5, 7, 8}, // AKWF_oscchip_0003
    {1, 63, 0, 0, 0, 0, 0, 0, 3, 62, 0, 0, 0, 0}, // AKWF_sinharm_0003
};
constexpr unsigned legacy_count = sizeof legacy / sizeof *legacy;
static_assert(legacy_count + sizeof partials / sizeof *partials == count);
} // namespace np_waves
#endif
