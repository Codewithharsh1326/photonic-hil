#ifndef READOUT_WEIGHTS_H
#define READOUT_WEIGHTS_H

#include <stdint.h>

#define NUM_MODES 8
#define NUM_CLASSES 10
static const float READOUT_W_SCALE = 0.03054079f;

static const int8_t READOUT_W[NUM_CLASSES][NUM_MODES] = {
  {8, 55, -44, -29, 38, 102, 42, 115},
  {-67, -8, 74, 87, 25, 64, 38, 69},
  {-51, 58, 17, 7, 5, -2, -11, -55},
  {-7, 12, 4, 72, -19, 64, -22, -38},
  {41, -11, -4, -7, 65, 14, -48, 53},
  {34, -2, -2, 39, 27, 43, -23, 54},
  {-17, 45, -9, 20, 83, -19, 18, -93},
  {35, -49, 19, 9, -6, 86, 127, 28},
  {3, -4, 32, 29, -9, -36, -108, -4},
  {58, -25, 5, 7, 36, 32, 12, 27},
};

static const int32_t READOUT_B[NUM_CLASSES] = {
  -53, -60, 55, 44, 16, 16, 22, -97, 74, -1
};

#endif
