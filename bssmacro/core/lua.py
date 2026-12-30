"""A small, closed-in reader of Lua, for gathering patterns that strangers wrote.

Revolution Macro's patterns are Lua scripts, and people pass them on. A real Lua,
even one with its libraries taken out, runs as machine code inside the macro, can
use up all memory, and can't be stopped. This one runs nothing but what is in this
file: there is no way from a script to a file, the network, the keyboard or Python.
What it may call is handed to :meth:`Script.run`, and there's a limit to everything
it could use up: steps, time, the size of a text or a table, calls inside calls.

It knows what patterns use: numbers, strings, tables, functions, ``if``, ``while``,
``repeat``, both kinds of ``for``, ``math`` and ``string.format``. Not: ``goto``,
``...``, methods (``a:b()``), metatables, coroutines, and the rest of the libraries.
"""

from __future__ import annotations

import math
import random
import re
import time
from collections.abc import Callable
from typing import Any

LONGEST = 64_000        # letters in a script
STEPS = 100_000         # a pattern takes some hundreds; this many take a tenth of a second
DEEPEST = 40            # brackets, blocks and calls inside each other
LONGEST_TEXT = 2_000    # letters in a string that a script puts together
BIGGEST = 1_000         # things in a table
SECONDS = 0.3           # should steps be slow ones


class ScriptError(Exception):
    """What's wrong with a script, in words for whoever wrote it."""

    def __init__(self, text: str, line: int = 0):
        super().__init__(text)
        self.text, self.line = text, line

    def __str__(self) -> str:
        return f"Line {self.line}: {self.text}" if self.line else self.text


class Table(dict):
    """A Lua table. ``fixed`` ones belong to the macro: a script can't change them."""

    fixed = False
    __hash__ = object.__hash__      # by which one it is, as in Lua, not by what's in it

    def __eq__(self, other: object) -> bool:
        return self is other

    def __ne__(self, other: object) -> bool:
        return self is not other

    def length(self) -> int:
        n = len(self)
        if n and float(n) in self:
            return n
        n = 0
        while float(n + 1) in self:
            n += 1
        return n


class _Break(Exception):
    pass


class _Return(Exception):
    def __init__(self, values: list):
        self.values = values


# --------------------------------------------------------------------- words
_WORD = re.compile(r"""
    (?P<space>\s+|--\[\[.*?\]\]|--(?!\[\[)[^\n]*)
  | (?P<number>0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
  | (?P<name>[A-Za-z_]\w*)
  | (?P<text>"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|\[\[.*?\]\])
  | (?P<sign>\.\.\.|==|~=|<=|>=|\.\.|::|[-+*/%^\#<>=(){}\[\];:,.])
""", re.VERBOSE | re.DOTALL | re.ASCII)
_KEYWORDS = frozenset("and break do else elseif end false for function goto if in local nil not or "
                      "repeat return then true until while".split())
_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"', "'": "'"}


def _words(source: str) -> list[tuple[str, Any, int]]:
    """(kind, value, line) of each word; keywords and signs are kinds of their own."""
    out, at, line = [], 0, 1
    while at < len(source):
        m = _WORD.match(source, at)
        if m is None:
            raise ScriptError(f"“{source[at]}” doesn't belong here.", line)
        kind, word = m.lastgroup, m.group()
        if word in ("[", "-") and source.startswith(("[[", "--[["), at):
            raise ScriptError("this never ends: “]]” is missing.", line)
        if kind == "number":
            hexed = word[:2] in ("0x", "0X")
            if hexed and len(word) > 18:
                raise ScriptError("that number is too big.", line)
            out.append((kind, float(int(word, 16)) if hexed else float(word), line))
        elif kind == "name":
            out.append((word if word in _KEYWORDS else kind, word, line))
        elif kind == "text":
            value = word[2:-2] if word[0] == "[" else re.sub(
                r"\\(.)", lambda e: _ESCAPES.get(e[1], e[1]), word[1:-1], flags=re.DOTALL)
            out.append((kind, value, line))
        elif kind == "sign":
            out.append((word, word, line))
        line += word.count("\n")
        at = m.end()
    out.append(("end of the script", None, line))
    return out


# -------------------------------------------------------------------- values
def true(value: Any) -> bool:
    return value is not None and value is not False


def kind_of(value: Any) -> str:
    if value is None:
        return "nil"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    return "table" if isinstance(value, Table) else "function"


def text_of(value: Any) -> str:
    if value is None:
        return "nil"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() and abs(value) < 1e15 else f"{value:.14g}"
    return value if isinstance(value, str) else kind_of(value)


def number_of(value: Any, what: str = "this") -> float:
    """A number, also from a string that is one, as Lua does."""
    if isinstance(value, float):
        return value
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            pass
    raise ScriptError(f"{what} should be a number, not {kind_of(value)}.")


def _divide(a: float, b: float) -> float:
    if b:
        return a / b
    return math.nan if not a or a != a else math.copysign(math.inf, a) * math.copysign(1.0, b)


def _modulo(a: float, b: float) -> float:
    if not b or math.isinf(a):
        return math.nan
    return a % b


def _power(a: float, b: float) -> float:
    try:
        value = a ** b
    except (OverflowError, ZeroDivisionError):
        return math.inf
    return math.nan if isinstance(value, complex) else value


def _join(a: Any, b: Any) -> str:
    for value in (a, b):
        if not isinstance(value, (str, float)):
            raise ScriptError(f"can't join a {kind_of(value)} to a text.")
    out = text_of(a) + text_of(b)
    if len(out) > LONGEST_TEXT:
        raise ScriptError("this text gets too long.")
    return out


def _less(a: Any, b: Any, equal: bool) -> bool:
    if kind_of(a) != kind_of(b) or not isinstance(a, (float, str)):
        raise ScriptError(f"can't compare a {kind_of(a)} with a {kind_of(b)}.")
    return a <= b if equal else a < b


def _equal(a: Any, b: Any) -> bool:
    return kind_of(a) == kind_of(b) and a == b


def _maths(does: Callable[[float, float], float]) -> Callable[[Any, Any], float]:
    return lambda a, b: does(number_of(a), number_of(b))


# How tight each binds: (left, right). Right is lower for those that go from the right.
_BINDS: dict[str, tuple[int, int, Callable | None]] = {
    "or": (1, 1, None), "and": (2, 2, None),
    "<": (3, 3, lambda a, b: _less(a, b, False)), ">": (3, 3, lambda a, b: _less(b, a, False)),
    "<=": (3, 3, lambda a, b: _less(a, b, True)), ">=": (3, 3, lambda a, b: _less(b, a, True)),
    "==": (3, 3, _equal), "~=": (3, 3, lambda a, b: not _equal(a, b)),
    "..": (5, 4, _join),
    "+": (6, 6, _maths(lambda a, b: a + b)), "-": (6, 6, _maths(lambda a, b: a - b)),
    "*": (7, 7, _maths(lambda a, b: a * b)), "/": (7, 7, _maths(_divide)),
    "%": (7, 7, _maths(_modulo)), "^": (10, 9, _maths(_power)),
}
_UNARY = 8


class _Scope:
    __slots__ = ("names", "outer")

    def __init__(self, outer: "_Scope | None" = None):
        self.names: dict[str, Any] = {}
        self.outer = outer

    def holder(self, name: str) -> "_Scope":
        """The scope that has it, or else the outermost: that's where globals are."""
        scope = self
        while name not in scope.names and scope.outer is not None:
            scope = scope.outer
        return scope


Do = Callable[[_Scope], Any]


# -------------------------------------------------------------------- script
class Script:
    """A script, read and found to be well formed. ``run`` it as often as you like."""

    def __init__(self, source: str):
        if len(source) > LONGEST:
            raise ScriptError(f"it's longer than {LONGEST:,} letters.")
        self._words = _words(source.lstrip("\ufeff"))
        self._at = self._depth = 0
        self.line = self.steps = self.calls = 0
        self._late = math.inf
        try:
            self._body = self._block()
        except RecursionError:
            raise ScriptError("too much inside each other.", self._words[self._at][2]) from None
        if self._kind != "end of the script":
            self._wrong()

    def run(self, names: dict[str, Any]) -> None:
        """Run it once, from the top, with nothing but ``names`` and the plain library."""
        self.steps = self.calls = 0
        self.line = 1
        self._late = time.perf_counter() + SECONDS
        scope = _Scope()
        scope.names.update(library())
        scope.names.update(names)
        try:
            self._body(_Scope(scope))
        except _Return:
            pass
        except _Break:
            raise ScriptError("a break outside of a loop.", self.line) from None
        except ScriptError as exc:
            exc.line = exc.line or self.line
            raise
        except RecursionError:
            raise ScriptError("too much inside each other.", self.line) from None

    def _step(self) -> None:
        self.steps += 1
        if self.steps > STEPS or not self.steps % 64 and time.perf_counter() > self._late:
            raise ScriptError("it goes on and on without walking or waiting.")

    # ------------------------------------------------------------- reading
    @property
    def _kind(self) -> str:
        return self._words[self._at][0]

    def _wrong(self) -> None:
        kind, value, line = self._words[self._at]
        shown = kind if value is None else f"“{text_of(value)[:30]}”"
        raise ScriptError(f"{shown} doesn't belong here.", line)

    def _next(self, kind: str = "") -> Any:
        if kind and self._kind != kind:
            _k, value, line = self._words[self._at]
            shown = "the end of the script" if value is None else f"“{text_of(value)[:30]}”"
            raise ScriptError(f"expected {'a name' if kind == 'name' else f'“{kind}”'} before {shown}.",
                              line)
        self._at += 1
        return self._words[self._at - 1][1]

    def _if(self, kind: str) -> bool:
        if self._kind != kind:
            return False
        self._at += 1
        return True

    def _deeper(self, read: Callable[[], Any]) -> Any:
        self._depth += 1
        if self._depth > DEEPEST:
            raise ScriptError("too much inside each other.", self._words[self._at][2])
        try:
            return read()
        finally:
            self._depth -= 1

    def _block(self) -> Do:
        return self._deeper(self._statements)

    def _statements(self) -> Do:
        """All up to the word that ends it, which is left for the caller."""
        todo: list[tuple[int, Do]] = []
        while self._kind not in ("end", "else", "elseif", "until", "end of the script"):
            if self._if(";"):
                continue
            line = self._words[self._at][2]
            last = self._kind in ("return", "break")
            todo.append((line, self._statement()))
            self._if(";")
            if last:
                break

        def do(scope: _Scope) -> None:
            for line, statement in todo:
                self.line = line
                self._step()
                statement(scope)
        return do

    def _statement(self) -> Do:
        kind = self._kind
        read = {"local": self._local, "if": self._branch, "while": self._while, "for": self._for,
                "repeat": self._repeat, "function": self._named_function, "return": self._return,
                "do": self._do}.get(kind)
        if read is not None:
            self._at += 1
            return read()
        if self._if("break"):
            def leave(_scope: _Scope) -> None:
                raise _Break
            return leave
        if kind in ("goto", "::"):
            raise ScriptError("goto isn't supported.", self._words[self._at][2])
        return self._call_or_set()

    def _do(self) -> Do:
        body = self._block()
        self._next("end")
        return lambda scope: body(_Scope(scope))

    def _local(self) -> Do:
        if self._if("function"):
            name = self._next("name")
            make = self._function(name)

            def define(scope: _Scope) -> None:
                scope.names[name] = None        # so it can call itself
                scope.names[name] = make(scope)
            return define
        names = [self._next("name")]
        while self._if(","):
            names.append(self._next("name"))
        values = self._list() if self._if("=") else lambda _scope: []

        def do(scope: _Scope) -> None:
            got = values(scope)
            for i, name in enumerate(names):
                scope.names[name] = got[i] if i < len(got) else None
        return do

    def _branch(self) -> Do:
        ways: list[tuple[Do, Do]] = []
        other: Do | None = None
        while True:
            when = self._value()
            self._next("then")
            ways.append((when, self._block()))
            if self._if("elseif"):
                continue
            if self._if("else"):
                other = self._block()
            self._next("end")
            break

        def do(scope: _Scope) -> None:
            for when, body in ways:
                if true(when(scope)):
                    return body(_Scope(scope))
            if other is not None:
                other(_Scope(scope))
        return do

    def _while(self) -> Do:
        when = self._value()
        self._next("do")
        body = self._block()
        self._next("end")

        def do(scope: _Scope) -> None:
            while true(when(scope)):
                self._step()
                try:
                    body(_Scope(scope))
                except _Break:
                    return
        return do

    def _repeat(self) -> Do:
        body = self._block()
        self._next("until")
        until = self._value()

        def do(scope: _Scope) -> None:
            while True:
                self._step()
                inner = _Scope(scope)           # ``until`` may use its locals
                try:
                    body(inner)
                except _Break:
                    return
                if true(until(inner)):
                    return
        return do

    def _for(self) -> Do:
        names = [self._next("name")]
        if self._if("="):
            values = self._list()
            self._next("do")
            body = self._block()
            self._next("end")
            return self._count(names[0], values, body)
        while self._if(","):
            names.append(self._next("name"))
        self._next("in")
        source = self._list()
        self._next("do")
        body = self._block()
        self._next("end")

        def do(scope: _Scope) -> None:
            pairs = source(scope)
            if not pairs or not isinstance(pairs[0], list):
                raise ScriptError("a for loop goes over pairs(…) or ipairs(…).")
            for pair in pairs[0]:
                self._step()
                inner = _Scope(scope)
                inner.names.update(zip(names, (*pair, *[None] * len(names))))
                try:
                    body(inner)
                except _Break:
                    return
        return do

    def _count(self, name: str, values: Do, body: Do) -> Do:
        def do(scope: _Scope) -> None:
            got = [number_of(v, "each number of a for loop") for v in values(scope)]
            if len(got) not in (2, 3):
                raise ScriptError("a for loop counts from one number to another.")
            at, last, by = (*got, 1.0)[:3]
            if not by or not math.isfinite(at) or not math.isfinite(by):
                raise ScriptError("this for loop would never end.")
            while at <= last if by > 0 else at >= last:
                self._step()
                inner = _Scope(scope)
                inner.names[name] = at
                try:
                    body(inner)
                except _Break:
                    return
                at += by
        return do

    def _named_function(self) -> Do:
        name = self._next("name")
        if self._kind in (".", ":"):
            raise ScriptError("a function in a table isn't supported here.", self._words[self._at][2])
        make = self._function(name)

        def do(scope: _Scope) -> None:
            scope.holder(name).names[name] = make(scope)
        return do

    def _function(self, called: str = "") -> Do:
        """After the word ``function`` and the name."""
        self._next("(")
        names: list[str] = []
        while not self._if(")"):
            if self._kind == "...":
                raise ScriptError("“...” isn't supported.", self._words[self._at][2])
            names.append(self._next("name"))
            if self._kind != ")":
                self._next(",")
        body = self._block()
        self._next("end")

        def make(scope: _Scope) -> Callable:
            def call(*args: Any) -> list:
                self.calls += 1
                if self.calls > DEEPEST:
                    raise ScriptError(f"{called or 'a function'} calls itself too often.")
                inner = _Scope(scope)
                inner.names.update(zip(names, (*args, *[None] * len(names))))
                try:
                    body(inner)
                except _Return as back:
                    return back.values
                finally:
                    self.calls -= 1
                return []
            return call
        return make

    def _return(self) -> Do:
        values = (lambda _scope: []) if self._kind in (
            "end", "else", "elseif", "until", ";", "end of the script") else self._list()

        def do(scope: _Scope) -> None:
            raise _Return(values(scope))
        return do

    def _call_or_set(self) -> Do:
        value, put, many = self._suffixed()
        if put is None or self._kind not in ("=", ","):
            if many is None:
                self._wrong()
            return many
        puts = [put]
        while self._if(","):
            _value, put, _many = self._suffixed()
            if put is None:
                self._wrong()
            puts.append(put)
        self._next("=")
        values = self._list()

        def do(scope: _Scope) -> None:
            got = values(scope)
            for i, put in enumerate(puts):
                put(scope, got[i] if i < len(got) else None)
        return do

    # -------------------------------------------------------------- values
    def _list(self) -> Do:
        """Values with commas between them. A call at the end gives all it returns."""
        values, many = [], None
        while True:
            self._many = None
            values.append(self._value())
            many = self._many
            if not self._if(","):
                break

        def do(scope: _Scope) -> list:
            if many is None:
                return [v(scope) for v in values]
            return [v(scope) for v in values[:-1]] + many(scope)
        return do

    _many: Do | None = None     # of the value read last, if that's a call and nothing else

    def _value(self, least: int = 0) -> Do:
        return self._deeper(lambda: self._operation(least))

    def _operation(self, least: int) -> Do:
        sign = self._kind
        if sign in ("-", "not", "#"):
            self._at += 1
            of = self._value(_UNARY)
            self._many = None
            left = self._unary(sign, of)
        else:
            left = self._simple()
        while (bind := _BINDS.get(self._kind)) and bind[0] > least:
            sign = self._next()
            right = self._value(bind[1])
            self._many = None
            left = self._binary(sign, left, right, bind[2])
        return left

    @staticmethod
    def _unary(sign: str, of: Do) -> Do:
        if sign == "-":
            return lambda scope: -number_of(of(scope))
        if sign == "not":
            return lambda scope: not true(of(scope))

        def length(scope: _Scope) -> float:
            value = of(scope)
            if isinstance(value, Table):
                return float(value.length())
            if isinstance(value, str):
                return float(len(value))
            raise ScriptError(f"a {kind_of(value)} has no length.")
        return length

    def _binary(self, sign: str, left: Do, right: Do, does: Callable | None) -> Do:
        if does is None:
            stop = sign == "or"

            def pick(scope: _Scope) -> Any:
                value = left(scope)
                return value if true(value) is stop else right(scope)
            return pick

        def do(scope: _Scope) -> Any:
            self._step()
            return does(left(scope), right(scope))
        return do

    def _simple(self) -> Do:
        kind = self._kind
        self._many = None
        if kind in ("number", "text"):
            value = self._next()
            return lambda _scope: value
        if kind in ("nil", "true", "false"):
            self._at += 1
            value = {"nil": None, "true": True, "false": False}[kind]
            return lambda _scope: value
        if kind == "{":
            return self._table()
        if self._if("function"):
            make = self._function()
            self._many = None
            return make
        if kind == "...":
            raise ScriptError("“...” isn't supported.", self._words[self._at][2])
        value, _put, self._many = self._suffixed()
        return value

    def _table(self) -> Do:
        self._next("{")
        parts: list[tuple[Do | None, Do]] = []
        while not self._if("}"):
            if self._if("["):
                key = self._value()
                self._next("]")
                self._next("=")
                parts.append((key, self._value()))
            elif self._kind == "name" and self._words[self._at + 1][0] == "=":
                name = self._next()
                self._at += 1
                parts.append((lambda _scope, name=name: name, self._value()))
            else:
                parts.append((None, self._value()))
            if self._kind != "}" and not self._if(";"):
                self._next(",")
        self._many = None

        def do(scope: _Scope) -> Table:
            out, n = Table(), 0
            for key, value in parts:
                self._step()
                if key is None:
                    n += 1
                    _put(out, float(n), value(scope))
                else:
                    _put(out, key(scope), value(scope))
            return out
        return do

    def _suffixed(self) -> tuple[Do, Callable | None, Do | None]:
        """A name or a value in brackets, and the calls and keys after it: how to get
        it, how to set it (None if you can't), and all it gives if it's a call."""
        line = self._words[self._at][2]
        put: Callable | None = None
        many: Do | None = None
        if self._if("("):
            value = self._value()
            self._next(")")
            name = "that"
        elif self._kind == "name":
            name = self._next()

            def value(scope: _Scope, name: str = name) -> Any:
                return scope.holder(name).names.get(name)

            def put(scope: _Scope, new: Any, name: str = name) -> None:
                scope.holder(name).names[name] = new
        else:
            self._wrong()
        while True:
            if self._kind in (".", "["):
                if self._next() == ".":
                    word = self._next("name")
                    inside, key = f"{name}.{word}", lambda _scope, word=word: word
                else:
                    key = self._value()
                    self._next("]")
                    inside = f"{name}[…]"
                value, put, many = self._key(name, value, key)
                name = inside
            elif self._kind in ("(", "text", "{"):
                if self._kind == "(":
                    self._at += 1
                    args = self._list() if self._kind != ")" else lambda _scope: []
                    self._next(")")
                else:
                    only = self._simple()
                    args = lambda scope, only=only: [only(scope)]   # noqa: E731
                many = self._call(name, line, value, args)
                value, put = (lambda scope, many=many: (many(scope) or (None,))[0]), None
            elif self._kind == ":":
                raise ScriptError("calls with a colon aren't supported.", self._words[self._at][2])
            else:
                return value, put, many

    @staticmethod
    def _key(name: str, of: Do, key: Do) -> tuple[Do, Callable, None]:
        def table(scope: _Scope) -> Table:
            value = of(scope)
            if not isinstance(value, Table):
                raise ScriptError(f"{name} doesn't exist here.")
            return value

        def get(scope: _Scope) -> Any:
            return table(scope).get(key(scope))

        def put(scope: _Scope, new: Any) -> None:
            _put(table(scope), key(scope), new)
        return get, put, None

    def _call(self, name: str, line: int, of: Do, args: Do) -> Do:
        def do(scope: _Scope) -> list:
            self._step()
            call = of(scope)
            if not callable(call):
                raise ScriptError(f"{name} isn't something a pattern can call.", line)
            back = call(*args(scope))
            self.line = line
            return back if type(back) is list else [back]
        return do


def _put(table: Table, key: Any, value: Any) -> None:
    if table.fixed:
        raise ScriptError("this can only be read, not changed.")
    if key is None or key != key:
        raise ScriptError("a table can't have this as a key.")
    if value is None:
        table.pop(key, None)
    elif len(table) >= BIGGEST and key not in table:
        raise ScriptError(f"a table can't have more than {BIGGEST:,} things in it.")
    else:
        table[key] = value


# ------------------------------------------------------------------- library
def fixed(values: dict[Any, Any]) -> Table:
    out = Table(values)
    out.fixed = True
    return out


def _pairs(table: Any = None, *_rest: Any) -> list:
    if not isinstance(table, Table):
        raise ScriptError(f"pairs goes over a table, not a {kind_of(table)}.")
    return [list(table.items())]        # one value: the list of what to go over


def _ipairs(table: Any = None, *_rest: Any) -> list:
    if not isinstance(table, Table):
        raise ScriptError(f"ipairs goes over a table, not a {kind_of(table)}.")
    return [[(float(i), table[float(i)]) for i in range(1, table.length() + 1)]]


def _insert(table: Any = None, *args: Any) -> None:
    if not isinstance(table, Table) or len(args) not in (1, 2):
        raise ScriptError("table.insert needs a table and a value.")
    if len(args) == 1:
        return _put(table, float(table.length() + 1), args[0])
    raise ScriptError("table.insert only adds to the end here.")


_FORMAT = re.compile(r"%(%|[-+ 0]?\d{0,2}(?:\.\d)?[dfgs])")


def _format(form: Any = "", *args: Any) -> str:
    left = list(args)

    def put(m: re.Match) -> str:
        if m[1] == "%":
            return "%"
        if not left:
            raise ScriptError("string.format has more places than values.")
        value, kind = left.pop(0), m[1][-1]
        if kind == "s":
            return m[0] % text_of(value)
        n = number_of(value)
        return m[0] % (int(n) if kind == "d" and math.isfinite(n) else n if kind != "d" else 0)
    out = _FORMAT.sub(put, text_of(form))
    if len(out) > LONGEST_TEXT:
        raise ScriptError("this text gets too long.")
    return out


def _tonumber(value: Any = None, *_rest: Any) -> float | None:
    try:
        return number_of(value)
    except ScriptError:
        return None


def _error(what: Any = None, *_rest: Any) -> None:
    raise ScriptError(text_of(what)[:200])


def _assert(ok: Any = None, what: Any = "that wasn't so.", *_rest: Any) -> Any:
    return ok if true(ok) else _error(what)


def _random(low: Any = None, high: Any = None, *_rest: Any) -> float:
    if low is None:
        return random.random()
    a, b = (1.0, number_of(low)) if high is None else (number_of(low), number_of(high))
    if not (math.isfinite(a) and math.isfinite(b) and math.ceil(a) <= math.floor(b)):
        raise ScriptError("math.random goes from one whole number up to another.")
    return float(random.randint(math.ceil(a), math.floor(b)))


def _plain(does: Callable[..., float], least: int = 1) -> Callable[..., float]:
    """A function of numbers. What has no answer gives nan, as in Lua, never an error of Python's."""
    def call(*args: Any) -> float:
        numbers = [number_of(a) for a in (*args, *[None] * (least - len(args)))]
        try:
            return float(does(*numbers))
        except (ValueError, OverflowError, ZeroDivisionError):
            return math.nan
        except TypeError:
            raise ScriptError("too many numbers for this.") from None
    return call


def _whole(does: Callable[[float], int]) -> Callable[..., float]:
    return _plain(lambda x, *_: float(does(x)) if math.isfinite(x) else x)


def library() -> dict[str, Any]:
    """What every script has. New for each run, though nothing in it can be changed."""
    plain = {name: _plain(getattr(math, name)) for name in ("sqrt", "sin", "cos", "tan", "exp", "log",
                                                            "asin", "acos")}
    return {
        "math": fixed(plain | {
            "pi": math.pi, "huge": math.inf, "abs": _plain(abs), "atan": _plain(
                lambda y, x=1.0: math.atan2(y, x)), "atan2": _plain(math.atan2, 2),
            "floor": _whole(math.floor), "ceil": _whole(math.ceil),
            "min": _plain(lambda *n: min(n)), "max": _plain(lambda *n: max(n)),
            "fmod": _plain(math.fmod, 2), "pow": _plain(_power, 2), "rad": _plain(math.radians),
            "deg": _plain(math.degrees), "random": _random, "randomseed": lambda *_: None}),
        "string": fixed({"format": _format}),
        "table": fixed({"insert": _insert}),
        "pairs": _pairs, "ipairs": _ipairs, "tonumber": _tonumber, "error": _error, "assert": _assert,
        "tostring": lambda value=None, *_: text_of(value), "type": lambda value=None, *_: kind_of(value),
    }
