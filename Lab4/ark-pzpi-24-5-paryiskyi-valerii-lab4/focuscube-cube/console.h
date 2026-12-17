// FocusCube firmware – local configuration over the serial port.
//
// In the product the same commands come from the phone over Bluetooth LE; Wokwi does not
// simulate Bluetooth, so the serial monitor is the local configuration channel here.
#pragma once

#include "network.h"

namespace console {
// localStatus prints the timer and sensor part of the "status" command.
void begin(Shared* shared, void (*localStatus)());
// Reads characters without blocking; returns true when settings were changed locally.
bool poll();
}  // namespace console
