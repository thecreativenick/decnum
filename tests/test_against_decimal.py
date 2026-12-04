"""Results, and the exact set of flags raised, must equal Python's decimal module (libmpdec)."""

import decimal as D
import random

import pytest

import decnum as N

OPS = ["add", "subtract", "multiply", "divide", "compare", "quantize", "plus", "minus", "abs"]
UNARY = {"plus", "minus", "abs"}

FLAG_MAP = {D.Clamped: N.Clamped, D.DivisionByZero: N.DivisionByZero, D.Inexact: N.Inexact,
            D.Overflow: N.Overflow, D.Rounded: N.Rounded, D.Underflow: N.Underflow,
            D.InvalidOperation: N.InvalidOperation, D.Subnormal: N.Subnormal}


def contexts(rng):
    prec = rng.choice([1, 2, 3, 5, 9, 16, 28, rng.randint(1, 40)])
    emax = rng.choice([1, 9, 99, 999, rng.randint(prec, 2000)])
    emin = rng.choice([-emax, -emax + 1, -rng.randint(0, 2000)]) if emax else 0
    emin = min(emin, 0)
    rounding = rng.choice(N.ROUNDINGS)
    clamp = rng.choice([0, 0, 1])
    py = D.Context(prec=prec, rounding=getattr(D, rounding), Emin=emin, Emax=emax,
                   clamp=clamp, traps=[], flags=[])
    ours = N.Context(prec=prec, rounding=rounding, Emin=emin, Emax=emax, clamp=clamp, traps=[])
    return py, ours


def operand(rng, ctx: D.Context) -> str:
    r = rng.random()
    if r < 0.04:
        return rng.choice(["Inf", "-Infinity", "NaN", "-NaN", "sNaN", "NaN123", "-sNaN9",
                           "NaN" + "7" * rng.randint(1, 45)])
    sign = rng.choice(["", "-"])
    style = rng.random()
    if style < 0.3:
        coeff = rng.choice(["0", "1", "5", "9", "99", "10", "25", "50", "95", "999999"])
    else:
        n = rng.randint(1, ctx.prec + 4)
        coeff = "".join(rng.choice("0123456789" if rng.random() < 0.7 else "059")
                        for _ in range(n)).lstrip("0") or "0"
    # exponents around the interesting places: 0, Emin/Etiny and Emax
    exp = rng.choice([0, rng.randint(-8, 8), ctx.Emin - rng.randint(-3, ctx.prec + 4),
                      ctx.Emax - len(coeff) + rng.randint(-3, 3), rng.randint(-50, 50)])
    return f"{sign}{coeff}E{exp}"


def run_both(op, py, ours, a, b):
    da, db = D.Decimal(a), D.Decimal(b)
    na, nb = N.Decimal.from_string(a), N.Decimal.from_string(b)
    if op in UNARY:
        want = getattr(py, op)(da)
        got = getattr(ours, op)(na)
    else:
        want = getattr(py, op)(da, db)
        got = getattr(ours, op)(na, nb)
    want_flags = {FLAG_MAP[f] for f, on in py.flags.items() if on}
    return str(want), want_flags, str(got), set(ours.flags)


@pytest.mark.parametrize("op", OPS)
@pytest.mark.parametrize("seed", range(12))
def test_random_against_decimal(op, seed):
    rng = random.Random(f"{op}-{seed}")
    for _ in range(400):
        py, ours = contexts(rng)
        a, b = operand(rng, py), operand(rng, py)
        if op == "quantize" and rng.random() < 0.7:
            b = f"1E{rng.randint(py.Etiny() - 2, py.Emax + 2)}"
        want, want_flags, got, got_flags = run_both(op, py, ours, a, b)
        info = (op, a, b, py.prec, py.rounding, py.Emin, py.Emax, py.clamp)
        assert got == want, info
        assert got_flags == want_flags, info


def test_create_decimal_rounds_like_decimal():
    rng = random.Random(3)
    for _ in range(3000):
        py, ours = contexts(rng)
        s = operand(rng, py)
        if rng.random() < 0.05:
            s = rng.choice(["1e", "abc", "1.2.3", " 7 ", ".5", "5.", "+.1e-3", "--1"])
        want = py.create_decimal(s)
        got = ours.create_decimal(s)
        want_flags = {FLAG_MAP[f] for f, on in py.flags.items() if on}
        assert (str(got), set(ours.flags)) == (str(want), want_flags), (s, py)


@pytest.mark.parametrize("s", ["0", "-0", "0E-7", "1E+3", "123.456", "-1.5E-10", "0.000001",
                               "0.0000001", "1E-7", "12345678E+12", "NaN", "-sNaN42",
                               "Infinity", "-Inf", "5E-1000000", "0E+10", ".5", "5.", "1e2"])
def test_to_string_matches(s):
    assert str(N.Decimal.from_string(s)) == str(D.Decimal(s))
    assert N.Decimal.from_string(s).to_eng_string() == D.Decimal(s).to_eng_string()


def test_traps_raise():
    ctx = N.Context()  # default traps: InvalidOperation, DivisionByZero, Overflow
    one, zero = N.Decimal.from_string("1"), N.Decimal.from_string("0")
    with pytest.raises(N.DivisionByZero):
        ctx.divide(one, zero)
    with pytest.raises(N.InvalidOperation):
        ctx.divide(zero, zero)
    with pytest.raises(N.Overflow):
        N.Context(prec=3, Emax=5).multiply(N.Decimal.from_string("9E5"),
                                           N.Decimal.from_string("9E5"))
    assert issubclass(N.Underflow, N.Subnormal) and issubclass(N.Overflow, N.Inexact)


def test_huge_exponent_gap_stays_fast():
    ctx = N.Context(prec=28, traps=[])
    big = N.Decimal.from_string("1E+999999")
    tiny = N.Decimal.from_string("1E-999999")
    assert str(ctx.add(big, tiny)) == "1.000000000000000000000000000E+999999"
    assert N.Inexact in ctx.flags
