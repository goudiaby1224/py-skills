"""Re-check the Python version claims made in the chapter skills (stdlib unittest; Python 3.9+).

Each claim names the chapter and item it supports and the first version where the
feature or behavior applies. On any interpreter, the observed result must equal
`sys.version_info >= since`. Run on every supported version, for example:
    for v in 3.9 3.10 3.11 3.12 3.13 3.14 3.15; do
        uv run --no-project --python $v python -m unittest discover -s tests
    done
A failure means either a skill states the wrong version or a new release
changed the behavior; update the skill and this table together.
"""
from __future__ import annotations

import asyncio
import builtins
import collections.abc
import concurrent.futures
import contextlib
import copy
import dataclasses
import datetime
import decimal
import enum
import functools
import importlib.metadata
import importlib.resources
import inspect
import itertools
import os
import subprocess
import sys
import tempfile
import traceback
import typing
import unittest
import unittest.mock
import warnings
import zipfile
from typing import Callable, List, Optional, Tuple


def compiles(source: str) -> bool:
    try:
        compile(source, "<claim>", "exec", dont_inherit=True)
        return True
    except SyntaxError:
        return False


def evaluates(expression: str) -> bool:
    try:
        eval(expression, {"int": int, "str": str})
        return True
    except TypeError:
        return False


def raises(func: Callable[[], object], *errors: type) -> bool:
    try:
        func()
        return False
    except errors:
        return True


def warns(func: Callable[[], object], category: type) -> bool:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            func()
        except Exception:
            pass
    return any(issubclass(w.category, category) for w in caught)


def has_param(callable_obj: object, name: str) -> bool:
    try:
        return name in inspect.signature(callable_obj).parameters
    except (TypeError, ValueError):
        return False


# -- behavior probes ----------------------------------------------------------

def _enum_fstring_uses_name() -> bool:
    class S(str, enum.Enum):
        OK = "ok"
    return f"{S.OK}" != "ok"


def _intenum_str_is_value() -> bool:
    class I(enum.IntEnum):
        A = 1
    return str(I.A) == "1"


def _dataclass_rejects_unhashable_default() -> bool:
    import dataclasses

    @dataclasses.dataclass
    class Inner:
        x: int = 0

    def build() -> None:
        @dataclasses.dataclass
        class Outer:
            inner: Inner = Inner()
    return raises(build, ValueError)


def _classmethod_property_is_bound_method() -> bool:
    namespace: dict = {}
    exec("class C:\n    @classmethod\n    @property\n    def x(cls):\n        return 1\n",
         namespace)
    return namespace["C"].x != 1


def _partial_binds_self() -> bool:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        namespace: dict = {"partial": functools.partial}
        exec("class C:\n    f = partial(lambda *args: len(args), 1)\n", namespace)
        return namespace["C"]().f() == 2


def _set_name_error_unwrapped() -> bool:
    class Bad:
        def __set_name__(self, owner: type, name: str) -> None:
            raise ValueError("bad")

    try:
        type("Owner", (), {"field": Bad()})
    except ValueError:
        return True
    except RuntimeError:
        return False
    return False


def _close_returns_value() -> bool:
    def gen():
        try:
            yield 1
        except GeneratorExit:
            return "done"
    g = gen()
    next(g)
    return g.close() == "done"


def _exec_names_hidden_from_locals() -> bool:
    def run() -> bool:
        exec("x = 1")
        return "x" not in locals()
    return run()


def _timeout_errors_aliased() -> bool:
    return asyncio.TimeoutError is TimeoutError and concurrent.futures.TimeoutError is TimeoutError


def _single_arg_format_exception() -> bool:
    try:
        raise ValueError("x")
    except ValueError as error:
        return not raises(lambda: traceback.format_exception(error), TypeError)


def _second_cprofile_rejected() -> bool:
    import cProfile
    first, second = cProfile.Profile(), cProfile.Profile()
    first.enable()
    try:
        second.enable()
        second.disable()
        return False
    except ValueError:
        return True
    finally:
        first.disable()


def _finally_return_warns() -> bool:
    source = "def f():\n    try:\n        pass\n    finally:\n        return 1\n"
    return warns(lambda: compile(source, "<claim>", "exec", dont_inherit=True), SyntaxWarning)


def _invalid_escape_syntax_warning() -> bool:
    return warns(lambda: compile("x = '\\d'", "<claim>", "exec", dont_inherit=True), SyntaxWarning)


def _bool_notimplemented_raises() -> bool:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return raises(lambda: bool(NotImplemented), TypeError)


def _mock_rejects_assertion_typos() -> bool:
    return raises(lambda: unittest.mock.Mock().called_once_with, AttributeError)


def _unittest_exit_status_five() -> bool:
    with tempfile.TemporaryDirectory() as empty:
        result = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", empty],
                                capture_output=True)
    return result.returncode == 5


def _strptime_without_year_rejected() -> bool:
    def parse() -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("error", DeprecationWarning)
            datetime.datetime.strptime("03 15", "%m %d")
    return raises(parse, DeprecationWarning, ValueError)


def _singledispatch_union() -> bool:
    @functools.singledispatch
    def f(x: object) -> str:
        return "object"
    return not raises(lambda: f.register(typing.Union[int, str], lambda x: "union"), TypeError)


def _generic_namedtuple() -> bool:
    source = "T = typing.TypeVar('T')\nclass R(typing.NamedTuple, typing.Generic[T]):\n    x: int\n"
    return not raises(lambda: exec(source, {"typing": typing}), TypeError)


def _class_namespace_keys() -> set:
    namespace: dict = {}
    exec("class C:\n    def __init__(self):\n        self.a = 1\n", namespace)
    return set(vars(namespace["C"]))


def _module_missing(name: str) -> bool:
    """Import in an isolated interpreter (-I -S) so setuptools' distutils shim cannot interfere."""
    result = subprocess.run([sys.executable, "-I", "-S", "-c", f"import {name}"], capture_output=True)
    return result.returncode != 0


def _itertools_copy_rejected() -> bool:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return raises(lambda: copy.copy(itertools.count()), TypeError)


def _ctypes_pack_warns() -> bool:
    import ctypes
    if sys.platform == "win32":  # MSVC layout is the default there; the warning is non-Windows only
        return sys.version_info >= (3, 14)

    def build() -> None:
        class S(ctypes.Structure):
            _pack_ = 1
            _fields_ = [("a", ctypes.c_char), ("b", ctypes.c_int)]
    return warns(build, DeprecationWarning)


def _fromisoformat_z() -> bool:
    return not raises(lambda: datetime.datetime.fromisoformat("2026-01-01T00:00:00Z"), ValueError)


def _localcontext_keywords() -> bool:
    return not raises(lambda: decimal.localcontext(prec=5), TypeError)


def _entry_points_group() -> bool:
    return not raises(lambda: importlib.metadata.entry_points(group="console_scripts"), TypeError)


def _bytestring_deprecated() -> bool:
    # Subclassing and isinstance() warn from 3.12; plain attribute access only from 3.15.
    return warns(lambda: type("X", (collections.abc.ByteString,), {}), DeprecationWarning)


def _default_text_encoding_is_utf8() -> bool:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LC_", "LANG", "PYTHON"))}
    env["LC_ALL"] = "en_US.ISO8859-1"
    code = ("import locale, tempfile; locale.setlocale(locale.LC_ALL, ''); "
            "print(locale.nl_langinfo(locale.CODESET), tempfile.TemporaryFile('w').encoding)")
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    codeset, _, encoding = done.stdout.strip().partition(" ")
    if "8859" not in codeset:  # no Latin-1 locale here (musl calls every locale UTF-8): nothing tells versions apart
        return sys.version_info >= (3, 15)
    return encoding.lower().replace("-", "") == "utf8"


def _wait_for_keeps_a_late_cancellation() -> bool:
    async def main() -> bool:
        inner = asyncio.get_running_loop().create_future()
        outer = asyncio.ensure_future(asyncio.wait_for(inner, 5))
        await asyncio.sleep(0)
        inner.set_result(None)
        outer.cancel()
        return (await asyncio.gather(outer, return_exceptions=True))[0] is not None

    return asyncio.run(main())


def _linux_starts_workers_with_forkserver() -> bool:
    if sys.platform != "linux":  # other systems have their own defaults, so nothing tells the versions apart
        return sys.version_info >= (3, 14)
    code = "import multiprocessing; print(multiprocessing.get_start_method())"
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "forkserver"


def _lazy_modules_defers_imports() -> bool:
    source = "__lazy_modules__ = ['fractions']\nimport fractions, sys\nsys.exit('fractions' in sys.modules)\n"
    with tempfile.TemporaryDirectory() as folder:
        script = os.path.join(folder, "lazy_check.py")
        with open(script, "w", encoding="utf-8") as file:
            file.write(source)
        return subprocess.run([sys.executable, script], capture_output=True).returncode == 0


def _profile_import_warns() -> bool:
    command = [sys.executable, "-W", "error::DeprecationWarning", "-c", "import profile"]
    return subprocess.run(command, capture_output=True).returncode != 0


def _strptime_without_year_raises() -> bool:
    return raises(lambda: datetime.datetime.strptime("03 15", "%m %d"), ValueError)


def _runs(source: str, *flags: str) -> bool:
    """Whether a fresh interpreter runs the source without an error."""
    return subprocess.run([sys.executable, *flags, "-c", source], capture_output=True).returncode == 0


def _future_union_hint_resolves() -> bool:
    return _runs("from __future__ import annotations\nimport typing\ndef f(x: int | None): ...\ntyping.get_type_hints(f)")


def _metaclass_namespace_lacks_annotations() -> bool:
    seen: List[bool] = []

    class Meta(type):
        def __new__(mcls, name, bases, namespace):  # type: ignore[no-untyped-def]
            seen.append("__annotations__" in namespace)
            return super().__new__(mcls, name, bases, namespace)

    # compiled apart because this file's own future import would keep the annotations
    exec(compile("class C(metaclass=Meta):\n    a: int\n", "<claim>", "exec", dont_inherit=True), {"Meta": Meta})
    return seen == [False]


def _class_with_a_type_defined_later() -> Optional[type]:
    """Return a class whose field type does not exist yet, or None where the class statement itself fails."""
    source = "class Base:\n    a: int\nclass Order(Base):\n    buyer: Buyer\n    total: int\n"
    namespace: dict = {}
    # compiled apart because this file's own future import would turn the types into strings
    code = compile(source, "<claim>", "exec", dont_inherit=True)
    return None if raises(lambda: exec(code, namespace), NameError) else namespace["Order"]


def _get_annotations_rejects_a_type_defined_later() -> bool:
    cls = _class_with_a_type_defined_later()
    return cls is not None and raises(lambda: inspect.get_annotations(cls), NameError)


def _forwardref_format_reads_own_fields_in_order() -> bool:
    cls = _class_with_a_type_defined_later()
    if cls is None:
        return False
    import annotationlib
    return list(inspect.get_annotations(cls, format=annotationlib.Format.FORWARDREF)) == ["buyer", "total"]


def _semaphore_from_outside_the_loop_works() -> bool:
    return _runs("import asyncio\ns = asyncio.Semaphore(1)\nasync def use():\n    async with s:\n        await asyncio.sleep(0)\n"
                 "async def main():\n    await asyncio.gather(use(), use(), use())\nasyncio.run(main())")


def _suppress_reaches_into_groups() -> bool:
    group = getattr(builtins, "ExceptionGroup", None)
    if group is None:
        return False

    def suppressed() -> None:
        with contextlib.suppress(ValueError):
            raise group("g", [ValueError()])
    return not raises(suppressed, group)


def _reads_namespace_package_data(zipped: bool) -> bool:
    """Read a data file from a package without __init__.py, in a folder or in a ZIP file."""
    code = "import importlib.resources, sys; sys.path.insert(0, sys.argv[1]); " \
           "importlib.resources.files('nspkg').joinpath('data.txt').read_text()"
    with tempfile.TemporaryDirectory() as folder:
        root = os.path.join(folder, "site.zip" if zipped else "site")
        if zipped:
            with zipfile.ZipFile(root, "w") as archive:
                archive.writestr("nspkg/", "")  # zipapp writes folder entries; without one, importing needs 3.14
                archive.writestr("nspkg/data.txt", "x")
        else:
            os.makedirs(os.path.join(root, "nspkg"))
            with open(os.path.join(root, "nspkg", "data.txt"), "w", encoding="utf-8") as file:
                file.write("x")
        return subprocess.run([sys.executable, "-c", code, root], capture_output=True).returncode == 0


# (chapter, item, claim, since, probe); COVERAGE.md lists the skill for each chapter
CLAIMS: List[Tuple[str, str, str, Tuple[int, int], Callable[[], bool]]] = [
    ("01", "3/9", "match statement", (3, 10), lambda: compiles("match x:\n    case 1:\n        pass\n")),
    ("01", "3", "except* syntax", (3, 11), lambda: compiles("try:\n    pass\nexcept* ValueError:\n    pass\n")),
    ("01", "3", "type alias statement", (3, 12), lambda: compiles("type X = int\n")),
    ("01", "3", "int | None evaluated at runtime", (3, 10), lambda: evaluates("int | None")),
    ("01", "notes", "unparenthesized := in a subscript", (3, 10), lambda: compiles("a[i := 0]\n")),
    ("01", "notes", "except A, B without parentheses", (3, 14), lambda: compiles("try:\n    pass\nexcept ValueError, TypeError:\n    pass\n")),
    ("02", "10", "open() defaults to UTF-8 (PEP 686)", (3, 15), _default_text_encoding_is_utf8),
    ("02", "11", "same-quote f-string expressions (PEP 701)", (3, 12), lambda: compiles('f"{", ".join([])}"\n')),
    ("02", "12", "f-string of (str, Enum) member shows the name", (3, 11), _enum_fstring_uses_name),
    ("02", "12", "str() of IntEnum member is the value", (3, 11), _intenum_str_is_value),
    ("02", "13", "invalid escapes are SyntaxWarning", (3, 12), _invalid_escape_syntax_warning),
    ("02", "notes", "enum.StrEnum", (3, 11), lambda: hasattr(enum, "StrEnum")),
    ("02", "notes", "encoding='locale'", (3, 10), lambda: _runs("import os; open(os.devnull, encoding='locale')")),
    ("02", "notes", "template strings", (3, 14), lambda: compiles('t"x"\n')),
    ("03", "18", "zip(strict=True)", (3, 10), lambda: not raises(lambda: list(zip([1], [2], strict=True)), TypeError)),
    ("03", "24", "itertools.pairwise", (3, 10), lambda: hasattr(itertools, "pairwise")),
    ("03", "24", "itertools.batched", (3, 12), lambda: hasattr(itertools, "batched")),
    ("03", "24", "batched(strict=)", (3, 13), lambda: hasattr(itertools, "batched") and not raises(lambda: list(itertools.batched([1, 2], 2, strict=True)), TypeError)),
    ("03", "notes", "map(strict=True)", (3, 14), lambda: not raises(lambda: list(map(lambda a, b: a, [1], [2], strict=True)), TypeError)),
    ("03", "notes", "copying itertools iterators raises", (3, 14), _itertools_copy_rejected),
    ("03", "notes", "return in finally warns (PEP 765)", (3, 14), _finally_return_warns),
    ("04", "29", "dataclass slots=", (3, 10), lambda: has_param(__import__("dataclasses").dataclass, "slots")),
    ("04", "29", "dataclass kw_only= and KW_ONLY", (3, 10), lambda: hasattr(dataclasses, "KW_ONLY")),
    ("04", "29", "unquoted forward reference in a class body", (3, 14), lambda: _runs("class A:\n    b: B\nclass B: ...")),
    ("04", "29", "unhashable dataclass default rejected", (3, 11), _dataclass_rejects_unhashable_default),
    ("04", "notes", "copy.replace", (3, 13), lambda: hasattr(copy, "replace")),
    ("05", "32", "get_type_hints resolves X | None under the future import", (3, 10), _future_union_hint_resolves),
    ("05", "36", "datetime.UTC", (3, 11), lambda: hasattr(datetime, "UTC")),
    ("05", "36", "utcnow() deprecated", (3, 12), lambda: warns(datetime.datetime.utcnow, DeprecationWarning)),
    ("05", "36", "builtin sentinel()", (3, 15), lambda: hasattr(builtins, "sentinel")),
    ("05", "38", "typing.ParamSpec", (3, 10), lambda: hasattr(typing, "ParamSpec")),
    ("05", "38", "asyncio.iscoroutinefunction deprecated", (3, 14), lambda: warns(lambda: asyncio.iscoroutinefunction(len), DeprecationWarning)),
    ("05", "39", "functools.Placeholder", (3, 14), lambda: hasattr(functools, "Placeholder")),
    ("05", "39", "partial class attribute binds self", (3, 14), _partial_binds_self),
    ("05", "notes", "generic NamedTuple", (3, 11), _generic_namedtuple),
    ("05", "notes", "inspect.markcoroutinefunction", (3, 12), lambda: hasattr(inspect, "markcoroutinefunction")),
    ("05", "notes", "inspect.iscoroutinefunction recognizes AsyncMock", (3, 10), lambda: inspect.iscoroutinefunction(unittest.mock.AsyncMock())),
    ("06", "47", "multi-argument throw() deprecated", (3, 12), lambda: warns(lambda: (lambda g: (next(g), g.throw(ValueError, ValueError("x"), None)))((x for x in [1, 2])), DeprecationWarning)),
    ("06", "notes", "generator close() returns value", (3, 13), _close_returns_value),
    ("07", "50", "singledispatch union registration", (3, 11), _singledispatch_union),
    ("07", "52", "typing.Self", (3, 11), lambda: hasattr(typing, "Self")),
    ("07", "57", "subclassing ByteString deprecated", (3, 12), _bytestring_deprecated),
    ("07", "notes", "bool(NotImplemented) raises", (3, 14), _bool_notimplemented_raises),
    ("08", "59", "classmethod over property returns a bound method", (3, 13), _classmethod_property_is_bound_method),
    ("08", "61", "cached_property no longer locks", (3, 12), lambda: not hasattr(functools.cached_property(len), "lock")),
    ("08", "63/98", "__lazy_modules__ defers imports", (3, 15), _lazy_modules_defers_imports),
    ("08", "64", "__set_name__ errors propagate unwrapped", (3, 12), _set_name_error_unwrapped),
    ("08", "65", "inspect.get_annotations", (3, 10), lambda: hasattr(inspect, "get_annotations")),
    ("08", "65", "get_annotations() raises while a field type is not defined", (3, 14),
     _get_annotations_rejects_a_type_defined_later),
    ("08", "65", "get_annotations(format=FORWARDREF) reads those fields", (3, 14),
     _forwardref_format_reads_own_fields_in_order),
    ("08", "65", "metaclass namespace has no __annotations__", (3, 14), _metaclass_namespace_lacks_annotations),
    ("08", "notes", "entry_points(group=)", (3, 10), _entry_points_group),
    ("08", "notes", "entry_points() dict .get() removed", (3, 12), lambda: not hasattr(importlib.metadata.entry_points(), "get")),
    ("08", "notes", "AttributeError name= keyword", (3, 10), lambda: not raises(lambda: AttributeError("x", name="y"), TypeError)),
    ("08", "notes", "__firstlineno__", (3, 13), lambda: "__firstlineno__" in _class_namespace_keys()),
    ("08", "notes", "__static_attributes__", (3, 13), lambda: {"__static_attributes__", "__firstlineno__"} <= _class_namespace_keys()),
    ("09", "67", "Popen(process_group=)", (3, 11), lambda: has_param(subprocess.Popen, "process_group")),
    ("09", "68", "sys._is_gil_enabled", (3, 13), lambda: hasattr(sys, "_is_gil_enabled")),
    ("09", "70", "queue.ShutDown", (3, 13), lambda: hasattr(__import__("queue"), "ShutDown")),
    ("09", "70", "asyncio.QueueShutDown", (3, 13), lambda: hasattr(asyncio, "QueueShutDown")),
    ("09", "74", "Executor.map(buffersize=)", (3, 14), lambda: has_param(concurrent.futures.Executor.map, "buffersize")),
    ("09", "75", "asyncio.TaskGroup", (3, 11), lambda: hasattr(asyncio, "TaskGroup")),
    ("09", "75", "a semaphore made outside the loop works when contended", (3, 10), _semaphore_from_outside_the_loop_works),
    ("09", "76", "contextlib.aclosing", (3, 10), lambda: hasattr(contextlib, "aclosing")),
    ("09", "76", "aiter and anext builtins", (3, 10), lambda: hasattr(builtins, "anext")),
    ("09", "77", "get_event_loop() without a loop warns or raises", (3, 12),
     lambda: not _runs("import asyncio; asyncio.get_event_loop()", "-W", "error::DeprecationWarning")),
    ("09", "77", "get_event_loop() without a loop raises", (3, 14), lambda: not _runs("import asyncio; asyncio.get_event_loop()")),
    ("09", "78", "asyncio.timeout", (3, 11), lambda: hasattr(asyncio, "timeout")),
    ("09", "78", "timeout errors aliased to TimeoutError", (3, 11), _timeout_errors_aliased),
    ("09", "78", "wait_for keeps a cancellation that comes as the inner operation completes", (3, 12),
     _wait_for_keeps_a_late_cancellation),
    ("09", "79", "forkserver as the default start method on Linux", (3, 14), _linux_starts_workers_with_forkserver),
    ("10", "82", "async nullcontext", (3, 10), lambda: hasattr(contextlib.nullcontext, "__aenter__")),
    ("10", "85", "ExceptionGroup", (3, 11), lambda: hasattr(builtins, "ExceptionGroup")),
    ("10", "87", "single-argument format_exception", (3, 10), _single_arg_format_exception),
    ("10", "87", "add_note", (3, 11), lambda: hasattr(BaseException, "add_note")),
    ("10", "91", "exec(globals=) keyword", (3, 13), lambda: not raises(lambda: exec("y = 1", globals={}), TypeError)),
    ("10", "91", "exec names hidden from locals()", (3, 13), _exec_names_hidden_from_locals),
    ("10", "notes", "suppress() reaches into an ExceptionGroup", (3, 12), _suppress_reaches_into_groups),
    ("10", "notes", "contextlib.chdir", (3, 11), lambda: hasattr(contextlib, "chdir")),
    ("10", "notes", "sys.exception()", (3, 11), lambda: hasattr(sys, "exception")),
    ("11", "92", "importing profile is deprecated", (3, 15), _profile_import_warns),
    ("11", "92", "second cProfile profiler rejected", (3, 12), _second_cprofile_rejected),
    ("11", "95", "ctypes _pack_ without _layout_ warns", (3, 14), _ctypes_pack_warns),
    ("11", "99", "collections.abc.Buffer", (3, 12), lambda: hasattr(collections.abc, "Buffer")),
    ("11", "notes", "bytearray.resize", (3, 14), lambda: hasattr(bytearray, "resize")),
    ("12", "102", "bisect key=", (3, 10), lambda: has_param(__import__("bisect").bisect_left, "key")),
    ("12", "104", "heapq max-heap functions", (3, 14), lambda: hasattr(__import__("heapq"), "heappush_max")),
    ("12", "105", "fromisoformat accepts Z", (3, 11), _fromisoformat_z),
    ("12", "105", "strptime %d without a year rejected under -W error", (3, 13), _strptime_without_year_rejected),
    ("12", "105", "strptime %d without a year raises", (3, 15), _strptime_without_year_raises),
    ("12", "106", "localcontext keyword arguments", (3, 11), _localcontext_keywords),
    ("12", "notes", "object.__getstate__", (3, 11), lambda: hasattr(object, "__getstate__")),
    ("12", "notes", "Decimal.from_number", (3, 14), lambda: hasattr(decimal.Decimal, "from_number")),
    ("13", "108", "assertEquals alias removed", (3, 12), lambda: not hasattr(unittest.TestCase, "assertEquals")),
    ("13", "108", "unittest.makeSuite removed", (3, 13), lambda: not hasattr(unittest, "makeSuite")),
    ("13", "108", "failUnless alias removed", (3, 12), lambda: not hasattr(unittest.TestCase, "failUnless")),
    ("13", "108", "unittest.findTestCases removed", (3, 13), lambda: not hasattr(unittest, "findTestCases")),
    ("13", "110", "TemporaryDirectory(ignore_cleanup_errors=)", (3, 10),
     lambda: has_param(tempfile.TemporaryDirectory, "ignore_cleanup_errors")),
    ("13", "110", "TestCase.enterContext", (3, 11), lambda: hasattr(unittest.TestCase, "enterContext")),
    ("13", "111", "Mock rejects assertion typos", (3, 12), _mock_rejects_assertion_typos),
    ("13", "notes", "assertNoLogs", (3, 10), lambda: hasattr(unittest.TestCase, "assertNoLogs")),
    ("13", "notes", "ThreadingMock", (3, 13), lambda: hasattr(unittest.mock, "ThreadingMock")),
    ("13", "notes", "TemporaryDirectory(delete=)", (3, 12), lambda: has_param(tempfile.TemporaryDirectory, "delete")),
    ("13", "notes", "NamedTemporaryFile(delete_on_close=)", (3, 12),
     lambda: has_param(tempfile.NamedTemporaryFile, "delete_on_close")),
    ("13", "notes", "unittest exits 5 when no tests ran", (3, 12), _unittest_exit_status_five),
    ("14", "116", "tomllib", (3, 11), lambda: not raises(lambda: __import__("tomllib"), ImportError)),
    ("14", "116", "distutils removed", (3, 12), lambda: _module_missing("distutils")),
    ("14", "116", "cgi removed", (3, 13), lambda: _module_missing("cgi")),
    ("14", "116", "imp and asyncore removed", (3, 12), lambda: all(map(_module_missing, ("imp", "asyncore")))),
    ("14", "116", "imghdr, telnetlib and pipes removed", (3, 13),
     lambda: all(map(_module_missing, ("imghdr", "telnetlib", "pipes")))),
    ("14", "122", "annotation-only names need no quotes", (3, 14), lambda: _runs("def f(x: Missing): ...")),
    ("14", "122", "lazy import statement", (3, 15), lambda: compiles("lazy import json\n")),
    ("14", "123", "warnings.deprecated", (3, 13), lambda: hasattr(warnings, "deprecated")),
    ("14", "123", "catch_warnings(action=)", (3, 11), lambda: has_param(warnings.catch_warnings, "action")),
    ("14", "123", "warn(skip_file_prefixes=)", (3, 12), lambda: not raises(
        lambda: warnings.warn("x", skip_file_prefixes=("x",)), TypeError)),
    ("14", "124", "typing.TypeAlias", (3, 10), lambda: hasattr(typing, "TypeAlias")),
    ("14", "124", "typing.override", (3, 12), lambda: hasattr(typing, "override")),
    ("14", "124", "typing.TypeIs", (3, 13), lambda: hasattr(typing, "TypeIs")),
    ("14", "125", "importlib.resources.files() without an argument", (3, 12),
     lambda: next(iter(inspect.signature(importlib.resources.files).parameters.values())).default is None),
    ("14", "125", "package data in a namespace package", (3, 10), lambda: _reads_namespace_package_data(zipped=False)),
    ("14", "125", "package data in a zipped namespace package", (3, 13), lambda: _reads_namespace_package_data(zipped=True)),
]


class VersionClaimTests(unittest.TestCase):
    def test_claims_match_running_interpreter(self) -> None:
        running = sys.version_info[:2]
        for chapter, item, claim, since, probe in CLAIMS:
            with self.subTest(chapter=chapter, item=item, claim=claim):
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    observed = bool(probe())
                expected = running >= since
                self.assertEqual(observed, expected,
                                 f"chapter {chapter} item {item}: {claim!r} documented for Python "
                                 f"{since[0]}.{since[1]}+, but Python {running[0]}.{running[1]} "
                                 f"observed {'present' if observed else 'absent'}")


class BridgeTests(unittest.TestCase):
    def test_what_another_thread_may_submit_to_a_loop(self) -> None:
        """Chapter 9, item 77: coroutines need run_coroutine_threadsafe; call_soon_threadsafe takes plain callbacks."""
        ran, errors = [], []

        async def work(name: str) -> None:
            ran.append(name)

        def submit(loop: asyncio.AbstractEventLoop, wrong: typing.Any) -> None:
            loop.call_soon_threadsafe(wrong)
            loop.call_soon_threadsafe(ran.append, "callback")
            asyncio.run_coroutine_threadsafe(work("coroutine"), loop).result(timeout=10)

        async def main() -> None:
            loop, wrong = asyncio.get_running_loop(), work("coroutine as a callback")
            loop.set_exception_handler(lambda _, context: errors.append(str(context["exception"])))
            await loop.run_in_executor(None, submit, loop, wrong)
            wrong.close()

        asyncio.run(main())
        self.assertEqual((ran, errors), (["callback", "coroutine"], ["'coroutine' object is not callable"]))


if __name__ == "__main__":
    unittest.main()
