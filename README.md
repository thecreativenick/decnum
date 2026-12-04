# decnum

Arbitrary-precision decimal arithmetic in pure Python, written from Mike Cowlishaw's General
Decimal Arithmetic specification (the standard behind IEEE 754-2008 decimal and Python's
`decimal` module). It doesn't use `decimal` itself. `decimal` (libmpdec) is only the test
oracle: every result and the exact set of raised flags have to match.

## Status

Early scaffold. Done so far:

- Numbers as sign, coefficient and exponent, plus Infinity, NaN and sNaN with payloads.
  Exact conversion from strings, and scientific and engineering string output.
- Contexts with precision, all 8 rounding modes, Emin, Emax, clamp, flags and traps, and the
  full set of conditions (Clamped, DivisionByZero, Inexact, InvalidOperation, Overflow,
  Rounded, Subnormal, Underflow).
- The rounding step from the spec: subnormal results, underflow, overflow to infinity or to
  the largest finite number depending on the rounding mode, and fold-down with clamp.
- Operations: create_decimal, plus, minus, abs, add, subtract, multiply, divide, compare and
  quantize, with NaN propagation and payload trimming.
- Random differential tests: operands and contexts are generated around the edges (Etiny,
  Emax, long coefficients, special values), and results and flags must equal `decimal`'s.

## Planned milestones

1. The rest of the arithmetic: divide_int, remainder, remainder_near, fma, max/min,
   next_plus/next_minus/next_toward, to_integral, logical and shift operations.
2. Correctly rounded sqrt, exp, ln, log10 and power, using Ziv-style loops that raise the
   working precision until the rounding is certain.
3. The official decTest suites (the same files CPython's test suite uses), with a runner that
   reads every directive and condition.
4. Formatting: Python's format spec mini-language for decimals, locale-free.
5. Speed: cached powers of ten, digit counts without string conversion, and a benchmark
   against `_pydecimal`, the pure-Python version that ships with CPython.

## Success bar

Zero failures on all decTest files for the implemented operations, and 10 million random
cases with the same result and flags as `decimal`. exp, ln and power stay correctly rounded at
1,000 digits, and on a mixed benchmark decnum is at least as fast as `_pydecimal`.

## Development

```bash
pip install -e .[dev]
pytest
```
