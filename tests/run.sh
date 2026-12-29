#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
mkdir -p bin .tmp
blood pkg fetch
blood test
blood lint
blood build todo.app.main -o bin/todo --dev
python3 tests/integration_adv.py
python3 tests/integration_adv2.py
python3 tests/integration_adv3.py
python3 tests/integration_adv4.py
python3 tests/integration_web_auth.py
