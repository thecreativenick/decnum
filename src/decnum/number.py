"""Decimal numbers and contexts, following the General Decimal Arithmetic specification.

A number is (sign, coefficient, exponent) for finite values, or a special value: Infinity,
NaN or sNaN (the NaNs carry an integer "payload"). Values are immutable. A Context holds
precision, rounding, exponent limits, clamp, and the flags and traps of the conditions.

Nothing here uses Python's decimal module; the tests compare against it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

ROUND_DOWN = "ROUND_DOWN"
ROUND_HALF_UP = "ROUND_HALF_UP"
ROUND_HALF_EVEN = "ROUND_HALF_EVEN"
ROUND_CEILING = "ROUND_CEILING"
ROUND_FLOOR = "ROUND_FLOOR"
ROUND_UP = "ROUND_UP"
ROUND_HALF_DOWN = "ROUND_HALF_DOWN"
ROUND_05UP = "ROUND_05UP"
ROUNDINGS = (ROUND_DOWN, ROUND_HALF_UP, ROUND_HALF_EVEN, ROUND_CEILING, ROUND_FLOOR, ROUND_UP,
             ROUND_HALF_DOWN, ROUND_05UP)


# conditions (signals)


class DecimalException(ArithmeticError):
    pass


class Clamped(DecimalException):
    pass


class InvalidOperation(DecimalException):
    pass


class DivisionByZero(DecimalException, ZeroDivisionError):
    pass


class Inexact(DecimalException):
    pass


class Rounded(DecimalException):
    pass


class Subnormal(DecimalException):
    pass


class Overflow(Inexact, Rounded):
    pass


class Underflow(Inexact, Rounded, Subnormal):
    pass


SIGNALS = (Clamped, DivisionByZero, Inexact, Overflow, Rounded, Underflow, InvalidOperation,
           Subnormal)


@dataclass(frozen=True)
class Decimal:
    sign: int  # 0 or 1
    coeff: int  # coefficient (finite) or NaN payload
    exp: int
    kind: str = "F"  # "F" finite, "I" infinity, "n" quiet NaN, "N" signaling NaN

    # construction and inspection

    @staticmethod
    def from_string(s: str) -> "Decimal":
        """Exact conversion, no rounding. Raises ValueError on bad syntax."""
        m = _NUMBER.fullmatch(s.strip())
        if not m:
            raise ValueError(f"invalid decimal string {s!r}")
        sign = 1 if m.group("sign") == "-" else 0
        if m.group("int") is not None:
            frac = m.group("frac") or ""
            exp = int(m.group("exp") or 0) - len(frac)
            return Decimal(sign, int(m.group("int") + frac), exp)
        if m.group("frac2") is not None:  # ".5" form
            frac = m.group("frac2")
            return Decimal(sign, int(frac), int(m.group("exp2") or 0) - len(frac))
        if m.group("inf"):
            return Decimal(sign, 0, 0, "I")
        payload = int(m.group("diag") or 0)
        return Decimal(sign, payload, 0, "N" if m.group("signal") else "n")

    @property
    def is_special(self) -> bool:
        return self.kind != "F"

    @property
    def is_nan(self) -> bool:
        return self.kind in "nN"

    @property
    def is_zero(self) -> bool:
        return self.kind == "F" and self.coeff == 0

    def digits(self) -> int:
        return len(str(self.coeff)) if self.coeff else 1

    def adjusted(self) -> int:
        return self.exp + self.digits() - 1 if self.kind == "F" else 0

    def __str__(self) -> str:
        return self.to_sci_string()

    def to_sci_string(self, eng: bool = False) -> str:
        sign = "-" if self.sign else ""
        if self.kind == "I":
            return sign + "Infinity"
        if self.is_nan:
            return sign + ("sNaN" if self.kind == "N" else "NaN") + (str(self.coeff)
                                                                      if self.coeff else "")
        digits = str(self.coeff)
        leftdigits = self.exp + len(digits)
        if self.exp <= 0 and leftdigits > -6:
            dotplace = leftdigits
        elif not eng:
            dotplace = 1
        elif self.coeff == 0:
            dotplace = (leftdigits + 1) % 3 - 1
        else:
            dotplace = (leftdigits - 1) % 3 + 1
        if dotplace <= 0:
            intpart, fracpart = "0", "." + "0" * (-dotplace) + digits
        elif dotplace >= len(digits):
            intpart, fracpart = digits + "0" * (dotplace - len(digits)), ""
        else:
            intpart, fracpart = digits[:dotplace], "." + digits[dotplace:]
        exp = "" if leftdigits == dotplace else "E%+d" % (leftdigits - dotplace)
        return sign + intpart + fracpart + exp

    def to_eng_string(self) -> str:
        return self.to_sci_string(eng=True)


_NUMBER = re.compile(r"""
    (?P<sign>[-+])?
    (?:
        (?P<int>\d+)(?:\.(?P<frac>\d*))?(?:[eE](?P<exp>[-+]?\d+))?
      | \.(?P<frac2>\d+)(?:[eE](?P<exp2>[-+]?\d+))?
      | (?P<inf>Inf(?:inity)?)
      | (?P<signal>s)?NaN(?P<diag>\d*)
    )
""", re.VERBOSE | re.IGNORECASE)


INF = (Decimal(0, 0, 0, "I"), Decimal(1, 0, 0, "I"))
QNAN = Decimal(0, 0, 0, "n")


def _pow10(n: int) -> int:
    return 10 ** n


class Context:
    def __init__(self, prec: int = 28, rounding: str = ROUND_HALF_EVEN, Emin: int = -999999,
                 Emax: int = 999999, clamp: int = 0, traps=None):
        if prec < 1:
            raise ValueError("precision must be at least 1")
        if rounding not in ROUNDINGS:
            raise ValueError(f"unknown rounding {rounding!r}")
        if Emin > 0 or Emax < 0:
            raise ValueError("Emin must be <= 0 and Emax >= 0")
        self.prec = prec
        self.rounding = rounding
        self.Emin = Emin
        self.Emax = Emax
        self.clamp = clamp
        self.traps = set(traps if traps is not None
                         else (InvalidOperation, DivisionByZero, Overflow))
        self.flags: set[type] = set()

    def Etiny(self) -> int:
        return self.Emin - self.prec + 1

    def Etop(self) -> int:
        return self.Emax - self.prec + 1

    # conditions

    def _signal(self, cond: type, result=None):
        """Record a condition; raise if it is trapped. Returns the default result."""
        self.flags.add(cond)
        if cond in self.traps:
            raise cond()
        return result

    def _invalid(self, nan_from: Decimal | None = None) -> Decimal:
        self._signal(InvalidOperation)
        if nan_from is not None:
            return self._fix_nan(Decimal(nan_from.sign, nan_from.coeff, 0, "n"))
        return QNAN

    def _overflow(self, sign: int) -> Decimal:
        self._signal(Overflow)
        r = self.rounding
        if r in (ROUND_HALF_UP, ROUND_HALF_EVEN, ROUND_HALF_DOWN, ROUND_UP):
            return INF[sign]
        if (sign == 0 and r == ROUND_CEILING) or (sign == 1 and r == ROUND_FLOOR):
            return INF[sign]
        return Decimal(sign, _pow10(self.prec) - 1, self.Etop())

    def _fix_nan(self, x: Decimal) -> Decimal:
        max_len = self.prec - self.clamp
        payload = str(x.coeff) if x.coeff else ""
        if len(payload) > max_len:
            payload = payload[len(payload) - max_len:].lstrip("0")
            return Decimal(x.sign, int(payload or 0), 0, x.kind)
        return x

    def _check_nans(self, a: Decimal, b: Decimal | None = None) -> Decimal | None:
        if a.kind == "N":
            return self._invalid(a)
        if b is not None and b.kind == "N":
            return self._invalid(b)
        if a.kind == "n":
            return self._fix_nan(a)
        if b is not None and b.kind == "n":
            return self._fix_nan(b)
        return None

    # rounding

    def _round_coeff(self, coeff: int, drop: int, sign: int, rounding=None) -> tuple[int, int]:
        """Drop the last `drop` digits of coeff. Returns (new coeff, changed) with
        changed = 0 if exact, 1 if rounded away from zero, -1 if truncated."""
        if drop <= 0:
            return coeff, 0
        p = _pow10(drop)
        q, r = divmod(coeff, p)
        if r == 0:
            return q, 0
        half = 5 * _pow10(drop - 1)
        mode = rounding or self.rounding
        if mode == ROUND_DOWN:
            up = False
        elif mode == ROUND_UP:
            up = True
        elif mode == ROUND_HALF_UP:
            up = r >= half
        elif mode == ROUND_HALF_DOWN:
            up = r > half
        elif mode == ROUND_HALF_EVEN:
            up = r > half or (r == half and q % 2 == 1)
        elif mode == ROUND_CEILING:
            up = sign == 0
        elif mode == ROUND_FLOOR:
            up = sign == 1
        else:  # ROUND_05UP: away from zero only if the last kept digit is 0 or 5
            up = q % 10 in (0, 5)
        return (q + 1, 1) if up else (q, -1)

    def _fix(self, x: Decimal) -> Decimal:
        """Round to precision and apply the exponent limits (the spec's "rounding" step)."""
        if x.is_special:
            return self._fix_nan(x) if x.is_nan else x
        Etiny, Etop = self.Etiny(), self.Etop()
        if x.coeff == 0:
            exp_max = Etop if self.clamp else self.Emax
            new_exp = min(max(x.exp, Etiny), exp_max)
            if new_exp != x.exp:
                self._signal(Clamped)
                return Decimal(x.sign, 0, new_exp)
            return x
        ndigits = x.digits()
        exp_min = ndigits + x.exp - self.prec
        if exp_min > Etop:
            ans = self._overflow(x.sign)
            self._signal(Inexact)
            self._signal(Rounded)
            return ans
        subnormal = exp_min < Etiny
        if subnormal:
            exp_min = Etiny
        if x.exp < exp_min:
            keep = ndigits + x.exp - exp_min
            coeff, exp = x.coeff, x.exp
            if keep < 0:  # far below: behaves like a tiny nonzero value
                coeff, exp, keep = 1, exp_min - 1, 0
            new, changed = self._round_coeff(coeff, (len(str(coeff)) - keep), x.sign)
            if changed > 0 and len(str(new)) > self.prec:
                new //= 10
                exp_min += 1
            if exp_min > Etop:
                ans = self._overflow(x.sign)
            else:
                ans = Decimal(x.sign, new, exp_min)
            if changed and subnormal:
                self._signal(Underflow)
            if subnormal:
                self._signal(Subnormal)
            if changed:
                self._signal(Inexact)
            self._signal(Rounded)
            if ans.is_zero:
                self._signal(Clamped)
            return ans
        if subnormal:
            self._signal(Subnormal)
        if self.clamp == 1 and x.exp > Etop:
            self._signal(Clamped)
            return Decimal(x.sign, x.coeff * _pow10(x.exp - Etop), Etop)
        return x

    def _rescale(self, x: Decimal, exp: int, rounding=None) -> Decimal:
        if x.coeff == 0:
            return Decimal(x.sign, 0, exp)
        if x.exp >= exp:
            return Decimal(x.sign, x.coeff * _pow10(x.exp - exp), exp)
        keep = x.digits() + x.exp - exp
        coeff = x.coeff
        if keep < 0:
            coeff, keep = 1, 0
            drop = 1
        else:
            drop = x.digits() - keep
        new, _ = self._round_coeff(coeff, drop, x.sign, rounding)
        return Decimal(x.sign, new, exp)

    # operations

    def create_decimal(self, s: str) -> Decimal:
        """Convert and round to this context. Unlike Decimal.from_string, surrounding
        whitespace is a syntax error here (as in the spec's to-number)."""
        if s != s.strip():
            return self._invalid()
        try:
            d = Decimal.from_string(s)
        except ValueError:
            return self._invalid()
        if d.is_nan and len(str(d.coeff) if d.coeff else "") > self.prec - self.clamp:
            return self._invalid()
        return self._fix(d)

    def plus(self, a: Decimal) -> Decimal:
        if a.is_nan:
            return self._check_nans(a)
        if a.is_zero and self.rounding != ROUND_FLOOR:
            a = Decimal(0, a.coeff, a.exp, a.kind)
        return self._fix(a)

    def minus(self, a: Decimal) -> Decimal:
        if a.is_nan:
            return self._check_nans(a)
        if a.is_zero and self.rounding != ROUND_FLOOR:
            a = Decimal(0, a.coeff, a.exp, a.kind)
        else:
            a = Decimal(1 - a.sign, a.coeff, a.exp, a.kind)
        return self._fix(a)

    def abs(self, a: Decimal) -> Decimal:
        if a.is_nan:
            return self._check_nans(a)
        return self.minus(a) if a.sign else self.plus(a)

    def add(self, a: Decimal, b: Decimal) -> Decimal:
        if a.is_special or b.is_special:
            nan = self._check_nans(a, b)
            if nan is not None:
                return nan
            if a.kind == "I":
                if b.kind == "I" and a.sign != b.sign:
                    return self._invalid()
                return a
            return b  # b is infinite
        exp = min(a.exp, b.exp)
        negativezero = int(self.rounding == ROUND_FLOOR and a.sign != b.sign)
        if a.is_zero and b.is_zero:
            sign = 1 if negativezero else min(a.sign, b.sign)
            return self._fix(Decimal(sign, 0, exp))
        if a.is_zero:
            exp = max(exp, b.exp - self.prec - 1)
            return self._fix(self._rescale(b, exp))
        if b.is_zero:
            exp = max(exp, a.exp - self.prec - 1)
            return self._fix(self._rescale(a, exp))

        # align exponents; a far smaller operand is replaced by a tiny stand-in that rounds
        # the same way, so huge exponent gaps never create huge integers
        (s1, c1, e1), (s2, c2, e2) = (a.sign, a.coeff, a.exp), (b.sign, b.coeff, b.exp)
        if e1 < e2:
            (s1, c1, e1), (s2, c2, e2) = (s2, c2, e2), (s1, c1, e1)
        # now e1 >= e2: operand 1 has the larger exponent
        limit = e1 + min(-1, len(str(c1)) - self.prec - 2)
        if len(str(c2)) + e2 - 1 < limit:
            c2, e2 = 1, limit
        c1 *= _pow10(e1 - e2)
        e = e2
        v1 = -c1 if s1 else c1
        v2 = -c2 if s2 else c2
        total = v1 + v2
        if total == 0:
            return self._fix(Decimal(negativezero, 0, e))
        return self._fix(Decimal(1 if total < 0 else 0, abs(total), e))

    def subtract(self, a: Decimal, b: Decimal) -> Decimal:
        if b.is_nan:
            nan = self._check_nans(a, b)
            if nan is not None:
                return nan
        return self.add(a, Decimal(1 - b.sign, b.coeff, b.exp, b.kind))

    def multiply(self, a: Decimal, b: Decimal) -> Decimal:
        sign = a.sign ^ b.sign
        if a.is_special or b.is_special:
            nan = self._check_nans(a, b)
            if nan is not None:
                return nan
            if (a.kind == "I" and b.is_zero) or (b.kind == "I" and a.is_zero):
                return self._invalid()
            return INF[sign]
        return self._fix(Decimal(sign, a.coeff * b.coeff, a.exp + b.exp))

    def divide(self, a: Decimal, b: Decimal) -> Decimal:
        sign = a.sign ^ b.sign
        if a.is_special or b.is_special:
            nan = self._check_nans(a, b)
            if nan is not None:
                return nan
            if a.kind == "I" and b.kind == "I":
                return self._invalid()
            if a.kind == "I":
                return INF[sign]
            self._signal(Clamped)  # finite / infinity
            return Decimal(sign, 0, self.Etiny())
        if b.is_zero:
            if a.is_zero:
                return self._invalid()  # 0 / 0 (DivisionUndefined)
            return self._signal(DivisionByZero, INF[sign])
        if a.is_zero:
            return self._fix(Decimal(sign, 0, a.exp - b.exp))
        shift = b.digits() - a.digits() + self.prec + 1
        exp = a.exp - b.exp - shift
        if shift >= 0:
            coeff, rem = divmod(a.coeff * _pow10(shift), b.coeff)
        else:
            coeff, rem = divmod(a.coeff, b.coeff * _pow10(-shift))
        if rem:
            if coeff % 5 == 0:
                coeff += 1  # a sticky digit so rounding sees "more than nothing" left over
        else:
            ideal = a.exp - b.exp
            while exp < ideal and coeff % 10 == 0:
                coeff //= 10
                exp += 1
        return self._fix(Decimal(sign, coeff, exp))

    def compare(self, a: Decimal, b: Decimal) -> Decimal:
        if a.is_nan or b.is_nan:
            return self._check_nans(a, b)
        c = compare_total_value(a, b)
        return Decimal(1 if c < 0 else 0, abs(c), 0)

    def quantize(self, a: Decimal, b: Decimal, rounding=None) -> Decimal:
        if a.is_special or b.is_special:
            nan = self._check_nans(a, b)
            if nan is not None:
                return nan
            if a.kind == "I" and b.kind == "I":
                return a
            return self._invalid()
        if not (self.Etiny() <= b.exp <= self.Emax):
            return self._invalid()
        if a.is_zero:
            return self._fix(Decimal(a.sign, 0, b.exp))
        if a.adjusted() > self.Emax or a.adjusted() - b.exp + 1 > self.prec:
            return self._invalid()
        ans = self._rescale(a, b.exp, rounding)
        if ans.adjusted() > self.Emax or ans.digits() > self.prec:
            return self._invalid()
        if not ans.is_zero and ans.adjusted() < self.Emin:
            self._signal(Subnormal)
        if ans.exp > a.exp:
            if compare_total_value(ans, a) != 0:
                self._signal(Inexact)
            self._signal(Rounded)
        return self._fix(ans)


def compare_total_value(a: Decimal, b: Decimal) -> int:
    """Numeric comparison of two non-NaN values: -1, 0 or 1."""
    ia = 0 if a.kind != "I" else (-1 if a.sign else 1)
    ib = 0 if b.kind != "I" else (-1 if b.sign else 1)
    if ia or ib:
        return (ia > ib) - (ia < ib)
    if a.is_zero:
        return 0 if b.is_zero else (1 if b.sign else -1)
    if b.is_zero:
        return -1 if a.sign else 1
    if a.sign != b.sign:
        return -1 if a.sign else 1
    flip = -1 if a.sign else 1
    if a.adjusted() != b.adjusted():
        return flip if a.adjusted() > b.adjusted() else -flip
    e = min(a.exp, b.exp)
    ca, cb = a.coeff * _pow10(a.exp - e), b.coeff * _pow10(b.exp - e)
    return 0 if ca == cb else (flip if ca > cb else -flip)
