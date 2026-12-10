from unittest import TestCase
from pyluca.expression import (
    _MAX_AST_DEPTH,
    _MAX_AST_NODES,
    _MAX_COLLECTION_LENGTH,
    _MAX_EXPRESSION_LENGTH,
    _MAX_ROUND_NDIGITS,
    _MAX_STRING_LENGTH,
    UnsafeExpressionError,
    safe_eval,
)


class _DummyEvent:
    def __init__(self, amount=100, tag='ok', _secret='hidden'):
        self.amount = amount
        self.tag = tag
        self._secret = _secret

    def helper_method(self):
        return 42


class TestExpression(TestCase):
    def _eval(self, expr, *, vars_dict=None, balances=None, context=None):
        data = vars_dict if vars_dict is not None else {'amount': 100, 'flag': False, 'tag': 'ok'}
        bal = balances if balances is not None else {'LOANS': 500, 'SAVINGS-BANK': 1200}
        ctx = context if context is not None else {'rate': 0.1, 'label': 'Bonus'}

        def resolve_name(name):
            if name in data:
                return data[name]
            raise KeyError(name)

        return safe_eval(
            expr,
            name_resolver=resolve_name,
            namespaces={
                'balance': lambda k: bal[k],
                'context': lambda k: ctx[k],
                'event': resolve_name,
            },
        )

    def test_valid_expressions(self):
        self.assertEqual(self._eval('amount + 50 - 10 * 2'), 130)
        self.assertEqual(self._eval('amount / 4'), 25.0)
        self.assertEqual(self._eval('amount // 3'), 33)
        self.assertEqual(self._eval('amount % 7'), 2)
        self.assertEqual(self._eval('-amount + +20'), -80)
        self.assertEqual(self._eval('min(amount, balance.LOANS, 50)'), 50)
        self.assertEqual(self._eval('max(amount, balance["SAVINGS-BANK"])'), 1200)
        self.assertEqual(self._eval('abs(-42.5)'), 42.5)
        self.assertEqual(self._eval('round(3.14159, 2)'), 3.14)
        self.assertEqual(self._eval('round(3.6)'), 4)
        self.assertEqual(self._eval('balance["SAVINGS-BANK"] + context["rate"] * amount'), 1210.0)
        self.assertEqual(self._eval('event.amount if not flag else 0'), 100)
        self.assertTrue(self._eval('50 < amount < 200 and tag in ("ok", "yes")'))
        self.assertTrue(self._eval('tag not in ["bad", "err"] and (None is None)'))
        self.assertFalse(self._eval('flag and (1 / 0 > 0)'))
        self.assertTrue(self._eval('True or (1 / 0 > 0)'))
        self.assertEqual(self._eval('"a" + "b"'), 'ab')
        self.assertEqual(self._eval('[1, 2] + [3]'), [1, 2, 3])

    def test_code_execution_and_builtin_escapes_rejected(self):
        attacks = [
            "__import__('os').system('echo pwned')",
            "open('/etc/passwd')",
            "eval('1 + 1')",
            "exec('import os')",
            "compile('1', '', 'eval')",
            "getattr(event, '__class__')",
            "globals()",
            "locals()",
            "vars()",
            "dir()",
            "type(1)",
            "breakpoint()",
        ]
        for expr in attacks:
            with self.subTest(expr=expr):
                with self.assertRaises(UnsafeExpressionError):
                    self._eval(expr)

    def test_object_model_dunder_and_unicode_escapes_rejected(self):
        attacks = [
            "().__class__.__bases__[0].__subclasses__()",
            "''.__class__.__mro__",
            "event.__class__",
            "event._secret",
            "amount.__class__",
            "balance.__dict__",
            "__class__",
            "_secret",
            "foo__bar",
            # Unicode NFKC identifier normalization bypass attempt (ᶜˡᵃˢˢ -> class)
            "().__ᶜˡᵃˢˢ__",
            "event.__ᶜˡᵃˢˢ__",
            # Method calls & chained attributes
            "'{0:99999999}'.format(1)",
            "'hello'.upper()",
            "event.tag.upper()",
            "balance.LOANS.real",
            # Arbitrary subscript / slice / non-string key
            "amount[0]",
            "()[0]",
            "[1, 2][0]",
            "balance[0]",
            "balance['A':'B']",
            # Disallowed calls on namespaces
            "balance('LOANS')",
            "context('rate')",
        ]
        for expr in attacks:
            with self.subTest(expr=expr):
                with self.assertRaises(UnsafeExpressionError):
                    self._eval(expr)

    def test_dos_and_resource_exhaustion_vectors_rejected(self):
        long_str = 'a' * (_MAX_STRING_LENGTH // 2 + 10)
        attacks = [
            # Power & bit-shift bombs
            "10 ** 100",
            "9 ** 9 ** 9",
            "1 << 1000000",
            "100 >> 1",
            # Sequence multiplication bombs
            "'a' * 100000",
            "100000 * 'a'",
            "[0] * 100000",
            "(0,) * 100000",
            # Format-string % width bombs & f-string bombs
            "'%100000000s' % 'a'",
            "'%s' % 1",
            "f'{1:100000000}'",
            # round() negative ndigits memory/CPU bomb
            f"round(10, -{_MAX_ROUND_NDIGITS + 1})",
            f"round(10, {_MAX_ROUND_NDIGITS + 1})",
            "round(10, True)",
            "round('10', 2)",
            # Expression length limit
            "1 + " * (_MAX_EXPRESSION_LENGTH // 4) + "1",
            # AST node count limit
            " + ".join(["1"] * (_MAX_AST_NODES // 2 + 5)),
            # Deep nesting / recursion limit
            "not " * (_MAX_AST_DEPTH + 5) + "True",
            # Oversized collection literal & concatenation
            "[" + ",".join(["1"] * (_MAX_COLLECTION_LENGTH + 1)) + "]",
            "(" + ",".join(["1"] * (_MAX_COLLECTION_LENGTH + 1)) + ")",
            "[" + ",".join(["1"] * 60) + "] + [" + ",".join(["1"] * 60) + "]",
            # String concatenation overflow
            "s + s",
        ]
        for expr in attacks:
            with self.subTest(expr=expr):
                with self.assertRaises(UnsafeExpressionError):
                    self._eval(expr, vars_dict={'s': long_str, 'amount': 100})

    def test_disallowed_syntax_rejected(self):
        disallowed = [
            "lambda x: x",
            "(lambda x: x)(1)",
            "[x for x in [1, 2]]",
            "(x for x in [1, 2])",
            "{x for x in [1, 2]}",
            "{'a': 1}",
            "{1, 2}",
            "(x := 1)",
            "b'bytes'",
            "...",
            "1j",
            "~1",
            "1 & 2",
            "1 | 2",
            "1 ^ 2",
            "round(1.234, ndigits=2)",
            "min(*[1, 2])",
            "",
            "   ",
            "1 +",
            "import os",
            "x = 1",
        ]
        for expr in disallowed:
            with self.subTest(expr=expr):
                with self.assertRaises(UnsafeExpressionError):
                    self._eval(expr)

    def test_callable_event_attribute_blocked_in_action(self):
        from datetime import datetime
        from pyluca.accountant import Accountant
        from pyluca.action import apply
        from pyluca.event import Event
        from pyluca.journal import Journal

        class CustomEvent(Event):
            def __init__(self):
                super().__init__('1', datetime(2022, 4, 21), datetime(2022, 4, 21))
                self.amount = 100
                self._secret = 999

            def compute(self):
                return 500

        config = {
            'account_types': {'ASSET': {'balance_type': 'DEBIT'}, 'INCOME': {'balance_type': 'CREDIT'}},
            'accounts': {'SAVINGS': {'type': 'ASSET'}, 'SALARY': {'type': 'INCOME'}},
            'rules': {},
            'actions_config': {
                'on_event': {
                    'CustomEvent': {
                        'actions': [
                            {'dr_account': 'SAVINGS', 'cr_account': 'SALARY', 'amount': 'compute', 'narration': 'x'}
                        ]
                    }
                }
            },
        }
        accountant = Accountant(Journal(), config, '1')
        with self.assertRaises(UnsafeExpressionError):
            apply(CustomEvent(), accountant)

        config['actions_config']['on_event']['CustomEvent']['actions'][0]['amount'] = "event['_secret']"
        with self.assertRaises(UnsafeExpressionError):
            apply(CustomEvent(), accountant)
