#!/usr/bin/env bash
# Builds and runs the logic tests on a PC (needs g++).
set -e
cd "$(dirname "$0")"
g++ -std=c++17 -Wall -Wextra -O1 test_logic.cpp ../logic.cpp -o /tmp/focuscube_test_logic
/tmp/focuscube_test_logic
