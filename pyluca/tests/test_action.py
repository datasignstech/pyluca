import copy
import json
from datetime import datetime
from unittest import TestCase
from pyluca.accountant import Accountant
from pyluca.action import apply, _normalize_action
from pyluca.expression import UnsafeExpressionError
from pyluca.event import Event
from pyluca.journal import Journal
from pyluca.ledger import Ledger

personal_fin_config = {
    'account_types': {
        'ASSET': {
            'balance_type': 'DEBIT'
        },
        'INCOME': {
            'balance_type': 'CREDIT'
        },
        'LIABILITY': {
            'balance_type': 'CREDIT'
        },
        'EXPENSE': {
            'balance_type': 'DEBIT'
        }
    },
    'accounts': {
        'SALARY': {'type': 'INCOME'},
        'SAVINGS_BANK': {'type': 'ASSET'},
        'MUTUAL_FUNDS': {'type': 'ASSET'},
        'LOANS': {'type': 'ASSET'},
        'CAR_EMI': {'type': 'EXPENSE'},
        'FREELANCING_INCOME': {'type': 'INCOME'},
        'LOANS_PAYBACK': {'type': 'ASSET'},
        'RISKY_LOANS': {'type': 'ASSET'},
        'MUTUAL_FUNDS_PNL': {'type': 'INCOME'},
        'CHARITY': {'type': 'EXPENSE'},
        'FIXED_DEPOSIT': {'type': 'ASSET'}
    },
    'rules': {},
    'actions_config': {
        'common_actions': {
            'charity': {
                'actions': [
                    {
                        'dr_account': 'CHARITY',
                        'cr_account': 'SAVINGS_BANK',
                        'amount': {'type': '*', 'a': 'amount', 'b': 0.01},
                        'narration': 'Give charity to {context.to} on {context.date}'
                    }
                ]
            },
            'fd': {
                'actions': [
                    {
                        'dr_account': 'FIXED_DEPOSIT',
                        'cr_account': 'SAVINGS_BANK',
                        'amount': 'context.another_amount',
                        'narration': 'Put in fixed deposit for {context.sub_narration}'
                    }
                ]
            }
        },
        'on_event': {
            'SalaryEvent': {
                'actions': [
                    {
                        'dr_account': 'SAVINGS_BANK',
                        'cr_account': 'SALARY',
                        'amount': 'amount',
                        'narration': 'Salary'
                    }
                ]
            },
            'InvestMFEvent': {
                'actions': [
                    {
                        'dr_account': 'MUTUAL_FUNDS',
                        'cr_account': 'SAVINGS_BANK',
                        'amount': 'amount',
                        'narration': 'Invest in MF'
                    }
                ]
            },
            'LendEvent': {
                'actions': [
                    {
                        'iff': {'type': '!', 'a': 'risky'},
                        'dr_account': 'LOANS',
                        'cr_account': 'SAVINGS_BANK',
                        'amount': 'amount',
                        'narration': 'Lend',
                        'meta': {
                            'due_date': 'due_date'
                        }
                    },
                    {
                        'iff': 'risky',
                        'dr_account': 'RISKY_LOANS',
                        'cr_account': 'SAVINGS_BANK',
                        'amount': 'amount',
                        'narration': 'Risky lend',
                        'meta': {
                            'due_date': 'due_date'
                        }
                    }
                ]
            },
            'ClearLoansEvent': {
                'actions': [
                    {
                        'dr_account': 'LOANS_PAYBACK',
                        'cr_account': 'LOANS',
                        'amount': 'balance.LOANS',
                        'narration': 'Clear off loans'
                    }
                ]
            },
            'LiquidLoanRepaymentsEvent': {
                'actions': [
                    {
                        'dr_account': 'SAVINGS_BANK',
                        'cr_account': 'LOANS_PAYBACK',
                        'amount': 'balance.LOANS_PAYBACK',
                        'narration': 'Liquidate loans payback'
                    }
                ]
            },
            'MFProfitEvent': {
                'actions': [
                    {
                        'dr_account': 'MUTUAL_FUNDS',
                        'cr_account': 'MUTUAL_FUNDS_PNL',
                        'amount': {
                            'type': '*',
                            'a': 'context.multiplier',
                            'b': 'balance.MUTUAL_FUNDS'
                        },
                        'narration': 'Mutual fund P&L'
                    }
                ]
            },
            'FreelancingSalaryEvent': {
                'actions': [
                    {
                        'dr_account': 'SAVINGS_BANK',
                        'cr_account': 'SALARY',
                        'amount': 'amount',
                        'narration': 'Salary'
                    },
                    {
                        'type': 'action.charity',
                        'context': {
                            'to': 'str.TATA Trusts',
                            'date': 'str.10/05/2022'
                        }
                    },
                    {
                        'type': 'action.fd',
                        'context': {
                            'another_amount': {'type': '*', 'a': 'amount', 'b': 0.09},
                            'sub_narration': 'str.Freelancing salary'
                        }
                    }
                ]
            }
        }
    }
}


class AmountEvent(Event):
    def __init__(
            self,
            event_id: str,
            amount: float,
            date: datetime,
            created_date: datetime,
            created_by: str = None
    ):
        self.amount = amount
        super(AmountEvent, self).__init__(event_id, date, created_date, created_by)


class SalaryEvent(AmountEvent):
    pass


class InvestMFEvent(AmountEvent):
    pass


class LendEvent(AmountEvent):
    def __init__(
            self,
            event_id: str,
            amount: float,
            due_date: str,
            date: datetime,
            created_date: datetime,
            created_by: str = None,
            risky: bool = False
    ):
        self.due_date = due_date
        self.risky = risky
        super(LendEvent, self).__init__(event_id, amount, date, created_date, created_by)


class ClearLoansEvent(Event):
    pass


class LiquidLoanRepaymentsEvent(Event):
    pass


class MFProfitEvent(Event):
    pass


class FreelancingSalaryEvent(AmountEvent):
    pass


class TestAction(TestCase):
    def test_config(self):
        config = {
            'account_types': {},
            'accounts': {},
            'rules': {},
            'actions_config': {
                'on_event': {
                    'Salary': {
                        'actions': [
                            {
                                'dr_account': 'X',
                                'cr_account': 'Y',
                                'amount': 'amount',
                                'narration': 'test'
                            }
                        ]
                    }
                }
            }
        }
        action = config['actions_config']['on_event']['Salary']['actions'][0]
        self.assertEqual(action.get('type'), None)
        self.assertEqual(action['dr_account'], 'X')
        self.assertEqual(action['cr_account'], 'Y')
        self.assertEqual(action['amount'], 'amount')
        self.assertEqual(action['narration'], 'test')

    def test_base(self):
        accountant = Accountant(Journal(), personal_fin_config, '1')
        event = SalaryEvent('1', 20000, datetime(2022, 4, 21), datetime(2022, 4, 21))
        apply(event, accountant)
        ledger = Ledger(accountant.journal, accountant.config)
        self.assertEqual(ledger.get_account_balance('SALARY'), 20000)
        self.assertEqual(ledger.get_account_balance('SAVINGS_BANK'), 20000)

        event = InvestMFEvent('2', 10000, datetime(2022, 4, 21), datetime(2022, 4, 21))
        apply(event, accountant)
        ledger = Ledger(accountant.journal, accountant.config)
        self.assertEqual(ledger.get_account_balance('SALARY'), 20000)
        self.assertEqual(ledger.get_account_balance('SAVINGS_BANK'), 10000)
        self.assertEqual(ledger.get_account_balance('MUTUAL_FUNDS'), 10000)

        event = LendEvent('3', 5000, '2022-6-21', datetime(2022, 4, 21), datetime(2022, 4, 21))
        apply(event, accountant)
        ledger = Ledger(accountant.journal, accountant.config)
        self.assertEqual(ledger.get_account_balance('SAVINGS_BANK'), 5000)
        self.assertEqual(ledger.get_account_balance('LOANS'), 5000)

        event = ClearLoansEvent('4', datetime(2022, 4, 25), datetime(2022, 4, 25))
        apply(event, accountant)
        ledger = Ledger(accountant.journal, accountant.config)
        self.assertEqual(ledger.get_account_balance('LOANS'), 0)

        event = LendEvent('5', 5000, '2022-6-21', datetime(2022, 4, 26), datetime(2022, 4, 26), risky=True)
        apply(event, accountant)
        ledger = Ledger(accountant.journal, accountant.config)
        self.assertEqual(ledger.get_account_balance('LOANS'), 0)
        self.assertEqual(ledger.get_account_balance('RISKY_LOANS'), 5000)
        self.assertEqual(ledger.get_account_balance('SAVINGS_BANK'), 0)

        apply(LiquidLoanRepaymentsEvent('7', datetime(2022, 4, 29), datetime(2022, 4, 29)), accountant)
        ledger = Ledger(accountant.journal, accountant.config)
        self.assertEqual(ledger.get_account_balance('LOANS'), 0)
        self.assertEqual(ledger.get_account_balance('LOANS_PAYBACK'), 0)
        self.assertEqual(ledger.get_account_balance('SAVINGS_BANK'), 5000)

    def test_context(self):
        accountant = Accountant(Journal(), personal_fin_config, '1')
        events = [
            SalaryEvent('1', 20000, datetime(2022, 4, 21), datetime(2022, 4, 21)),
            InvestMFEvent('2', 20000, datetime(2022, 4, 21), datetime(2022, 4, 21)),
            MFProfitEvent('3', datetime(2022, 4, 30), datetime(2022, 4, 30))
        ]
        for e in events:
            apply(e, accountant, {'multiplier': .18})
        ledger = Ledger(accountant.journal, accountant.config)
        self.assertEqual(ledger.get_account_balance('MUTUAL_FUNDS'), 20000 * 1.18)
        self.assertEqual(ledger.get_account_balance('MUTUAL_FUNDS_PNL'), 20000 * .18)

    def test_common_action(self):
        accountant = Accountant(Journal(), personal_fin_config, '1')
        events = [
            FreelancingSalaryEvent('1', 20000, datetime(2022, 4, 21), datetime(2022, 4, 21))
        ]
        for e in events:
            apply(e, accountant)
        ledger = Ledger(accountant.journal, accountant.config)
        self.assertEqual(ledger.get_account_balance('CHARITY'), 200)
        self.assertEqual(ledger.get_account_balance('FIXED_DEPOSIT'), 1800)
        self.assertEqual(ledger.get_account_balance('SAVINGS_BANK'), 20000 - 200 - 1800)

    def test_sub_narration(self):
        accountant = Accountant(Journal(), personal_fin_config, '1')
        events = [
            FreelancingSalaryEvent('1', 20000, datetime(2022, 4, 21), datetime(2022, 4, 21))
        ]
        for e in events:
            apply(e, accountant)
        for je in accountant.journal.entries:
            if je.account == 'CHARITY':
                self.assertEqual(je.narration, 'Give charity to TATA Trusts on 10/05/2022')
            if je.account == 'FIXED_DEPOSIT':
                self.assertEqual(je.narration, 'Put in fixed deposit for Freelancing salary')

    def test_externals(self):
        config = {**personal_fin_config}
        config['actions_config']['on_event']['SalaryEvent']['actions'] = [
            *config['actions_config']['on_event']['SalaryEvent']['actions'],
            {
                'type': 'external_action.check_balance',
                'context': {
                    'acct_name': 'str.SALARY',
                    'balance': 'balance.SALARY',
                    'date': 'date'
                }
            }
        ]

        local_state = {'checked': False}

        def __check_balance(acct_name: str, balance: str, date: datetime):
            assert acct_name == 'SALARY'
            assert balance == 20000
            assert date == datetime(2023, 1, 22)
            local_state['checked'] = True

        accountant = Accountant(Journal(), config, '1')
        events = [
            SalaryEvent('1', 20000, datetime(2023, 1, 22), datetime(2023, 1, 22))
        ]
        for e in events:
            apply(e, accountant, external_actions={'check_balance': __check_balance})

        self.assertTrue(local_state['checked'])

    def test_and_operator(self):
        config = {**personal_fin_config}
        config['actions_config'] = {**config['actions_config']}
        config['actions_config']['on_event'] = {**config['actions_config']['on_event']}
        config['actions_config']['on_event']['SalaryEvent'] = {**config['actions_config']['on_event']['SalaryEvent']}
        config['actions_config']['on_event']['SalaryEvent']['actions'] = [
            {
                'dr_account': 'SAVINGS_BANK',
                'cr_account': 'SALARY',
                'amount': 'amount',
                'narration': 'Salary'
            },
            {
                'iff': {
                    'type': 'and',
                    'a': {'type': '>', 'a': 'amount', 'b': 10000},
                    'b': {'type': '<', 'a': 'amount', 'b': 30000}
                },
                'dr_account': 'FIXED_DEPOSIT',
                'cr_account': 'SAVINGS_BANK',
                'amount': 5000,
                'narration': 'Conditional FD'
            }
        ]

        accountant = Accountant(Journal(), config, '1')
        event = SalaryEvent('1', 20000, datetime(2022, 4, 21), datetime(2022, 4, 21))
        apply(event, accountant)
        
        ledger = Ledger(accountant.journal, accountant.config)
        self.assertEqual(ledger.get_account_balance('FIXED_DEPOSIT'), 5000)
        self.assertEqual(ledger.get_account_balance('SAVINGS_BANK'), 15000)

    def test_or_operator(self):
        config = {**personal_fin_config}
        config['actions_config'] = {**config['actions_config']}
        config['actions_config']['on_event'] = {**config['actions_config']['on_event']}
        config['actions_config']['on_event']['SalaryEvent'] = {**config['actions_config']['on_event']['SalaryEvent']}
        config['actions_config']['on_event']['SalaryEvent']['actions'] = [
            {
                'dr_account': 'SAVINGS_BANK',
                'cr_account': 'SALARY',
                'amount': 'amount',
                'narration': 'Salary'
            },
            {
                'iff': {
                    'type': 'or',
                    'a': {'type': '<', 'a': 'amount', 'b': 10000},
                    'b': {'type': '>', 'a': 'amount', 'b': 15000}
                },
                'dr_account': 'FIXED_DEPOSIT',
                'cr_account': 'SAVINGS_BANK',
                'amount': 2000,
                'narration': 'Conditional FD'
            }
        ]

        accountant = Accountant(Journal(), config, '1')
        event = SalaryEvent('1', 20000, datetime(2022, 4, 21), datetime(2022, 4, 21))
        apply(event, accountant)
        
        ledger = Ledger(accountant.journal, accountant.config)
        self.assertEqual(ledger.get_account_balance('FIXED_DEPOSIT'), 2000)
        self.assertEqual(ledger.get_account_balance('SAVINGS_BANK'), 18000)

    def test_expression_amount_and_functions(self):
        config = copy.deepcopy(personal_fin_config)
        config['actions_config']['on_event']['SalaryEvent']['actions'] = [
            {
                'dr_account': 'SAVINGS_BANK',
                'cr_account': 'SALARY',
                'amount': 'amount',
                'narration': 'Salary'
            },
            {
                'dr_account': 'CHARITY',
                'cr_account': 'SAVINGS_BANK',
                'amount': 'round(min(amount * context.rate, 500) + abs(-10) - (20 // 4) + (7 % 4), 2)',
                'narration': 'Charity of {round(amount * context.rate, 2)}'
            },
            {
                'dr_account': 'FIXED_DEPOSIT',
                'cr_account': 'SAVINGS_BANK',
                'amount': 'max(0, balance.SAVINGS_BANK * 0.1) if amount >= 10000 else 0',
                'narration': 'FD from {balance["SAVINGS_BANK"]} and {balance.SALARY}'
            }
        ]

        accountant = Accountant(Journal(), config, '1')
        event = SalaryEvent('1', 20000, datetime(2022, 4, 21), datetime(2022, 4, 21))
        apply(event, accountant, context={'rate': 0.02})

        # Charity: min(400, 500) + 10 - 5 + 3 = 408
        # Savings before FD: 20000 - 408 = 19592
        # FD: 19592 * 0.1 = 1959.2
        self.assertEqual(accountant.ledger.get_account_balance('CHARITY'), 408)
        self.assertAlmostEqual(accountant.ledger.get_account_balance('FIXED_DEPOSIT'), 1959.2)
        self.assertAlmostEqual(accountant.ledger.get_account_balance('SAVINGS_BANK'), 19592 - 1959.2)

        charity_entries = [je for je in accountant.journal.entries if je.account == 'CHARITY']
        self.assertEqual(charity_entries[0].narration, 'Charity of 400.0')
        fd_entries = [je for je in accountant.journal.entries if je.account == 'FIXED_DEPOSIT']
        self.assertEqual(fd_entries[0].narration, 'FD from 19592.0 and 20000')

    def test_expression_iff_and_short_circuit(self):
        config = copy.deepcopy(personal_fin_config)
        config['actions_config']['on_event']['SalaryEvent']['actions'] = [
            {
                'dr_account': 'SAVINGS_BANK',
                'cr_account': 'SALARY',
                'amount': 'event.amount',
                'narration': 'Salary'
            },
            {
                'iff': '10000 < amount < 30000 and event_id in ("1", "2")',
                'dr_account': 'FIXED_DEPOSIT',
                'cr_account': 'SAVINGS_BANK',
                'amount': 'amount / 4',
                'narration': 'Conditional FD'
            },
            {
                # Short-circuit: 1 / 0 must not be evaluated when left side is False
                'iff': 'amount < 0 and (1 / 0 > 0)',
                'dr_account': 'CHARITY',
                'cr_account': 'SAVINGS_BANK',
                'amount': 100,
                'narration': 'Should skip'
            },
            {
                # Explicit boolean False skips the action
                'iff': False,
                'dr_account': 'CHARITY',
                'cr_account': 'SAVINGS_BANK',
                'amount': 100,
                'narration': 'Should also skip'
            }
        ]

        accountant = Accountant(Journal(), config, '1')
        event = SalaryEvent('1', 20000, datetime(2022, 4, 21), datetime(2022, 4, 21))
        apply(event, accountant)

        self.assertEqual(accountant.ledger.get_account_balance('FIXED_DEPOSIT'), 5000)
        self.assertEqual(accountant.ledger.get_account_balance('CHARITY'), 0)
        self.assertEqual(accountant.ledger.get_account_balance('SAVINGS_BANK'), 15000)

    def test_expression_in_context_meta_and_external_actions(self):
        config = copy.deepcopy(personal_fin_config)
        config['actions_config']['common_actions']['custom_fd'] = {
            'actions': [
                {
                    'dr_account': 'FIXED_DEPOSIT',
                    'cr_account': 'SAVINGS_BANK',
                    'amount': 'context["amt"] + context.bonus',
                    'narration': 'FD for {context.label}',
                    'meta': {
                        'pct': 'round((context.amt / amount) * 100, 1)',
                        'is_large': 'amount >= 10000'
                    }
                }
            ]
        }
        config['actions_config']['on_event']['SalaryEvent']['actions'] = [
            {
                'dr_account': 'SAVINGS_BANK',
                'cr_account': 'SALARY',
                'amount': 'amount',
                'narration': 'Salary'
            },
            {
                'type': 'action.custom_fd',
                'context': {
                    'amt': 'amount * 0.1',
                    'bonus': 250,
                    'label': "'Annual Bonus'"
                }
            },
            {
                'type': 'external_action.audit',
                'context': {
                    'net': 'balance.SAVINGS_BANK + balance.FIXED_DEPOSIT',
                    'tag': "'ok' if balance.FIXED_DEPOSIT > 2000 else 'low'"
                }
            }
        ]

        captured = {}

        def _audit(net, tag):
            captured['net'] = net
            captured['tag'] = tag

        accountant = Accountant(Journal(), config, '1')
        event = SalaryEvent('1', 20000, datetime(2022, 4, 21), datetime(2022, 4, 21))
        apply(event, accountant, external_actions={'audit': _audit})

        self.assertEqual(accountant.ledger.get_account_balance('FIXED_DEPOSIT'), 2250)
        self.assertEqual(captured, {'net': 20000, 'tag': 'ok'})

        fd_entry = [je for je in accountant.journal.entries if je.account == 'FIXED_DEPOSIT'][0]
        self.assertTrue(fd_entry.narration.startswith('FD for Annual Bonus ##'))
        meta_json = fd_entry.narration.split('##')[1]
        self.assertEqual(json.loads(meta_json), {'pct': 10.0, 'is_large': True})

    def test_expression_mixed_with_legacy_dict_operator(self):
        config = copy.deepcopy(personal_fin_config)
        config['actions_config']['on_event']['SalaryEvent']['actions'] = [
            {
                'dr_account': 'SAVINGS_BANK',
                'cr_account': 'SALARY',
                'amount': {'type': '+', 'a': 'amount * 0.5', 'b': 'amount * 0.5'},
                'narration': 'Mixed legacy and expression'
            }
        ]
        accountant = Accountant(Journal(), config, '1')
        event = SalaryEvent('1', 20000, datetime(2022, 4, 21), datetime(2022, 4, 21))
        apply(event, accountant)
        self.assertEqual(accountant.ledger.get_account_balance('SAVINGS_BANK'), 20000)

    def test_unsafe_expressions_rejected(self):
        unsafe_exprs = [
            "__import__('os').system('echo pwned')",
            "().__class__.__bases__[0].__subclasses__()",
            "event.__class__",
            "amount.__class__",
            "__class__",
            "open('/etc/passwd')",
            "eval('1 + 1')",
            "(lambda x: x)(1)",
            "10 ** 10000000",
            "'a' * 1000000",
            "1 +",
        ]
        event = SalaryEvent('1', 20000, datetime(2022, 4, 21), datetime(2022, 4, 21))
        for expr in unsafe_exprs:
            with self.subTest(expr=expr):
                config = copy.deepcopy(personal_fin_config)
                config['actions_config']['on_event']['SalaryEvent']['actions'] = [
                    {
                        'dr_account': 'SAVINGS_BANK',
                        'cr_account': 'SALARY',
                        'amount': expr,
                        'narration': 'Unsafe test'
                    }
                ]
                accountant = Accountant(Journal(), config, '1')
                with self.assertRaises(UnsafeExpressionError):
                    apply(event, accountant)

    def test_list_shorthand(self):
        config = {
            'account_types': personal_fin_config['account_types'],
            'accounts': personal_fin_config['accounts'],
            'rules': {},
            'actions_config': {
                'common_actions': {
                    'charity': {
                        'actions': [
                            [
                                'CHARITY',
                                'SAVINGS_BANK',
                                {'type': '*', 'a': 'amount', 'b': 0.01},
                                'Give charity to {context.to} on {context.date}'
                            ]
                        ]
                    }
                },
                'on_event': {
                    'SalaryEvent': {
                        'actions': [
                            ['SAVINGS_BANK', 'SALARY', 'amount', 'Salary']
                        ]
                    },
                    'InvestMFEvent': {
                        'actions': [
                            ['MUTUAL_FUNDS', 'SAVINGS_BANK', 'amount']
                        ]
                    },
                    'LendEvent': {
                        'actions': [
                            ['LOANS', 'SAVINGS_BANK', 'amount', 'Lend', 'not risky'],
                            ['RISKY_LOANS', 'SAVINGS_BANK', 'amount', 'Risky lend', 'risky']
                        ]
                    },
                    'FreelancingSalaryEvent': {
                        'actions': [
                            ['SAVINGS_BANK', 'SALARY', 'amount', 'Freelancing', None],
                            {
                                'type': 'action.charity',
                                'context': {
                                    'to': 'str.TATA Trusts',
                                    'date': 'str.10/05/2022'
                                }
                            }
                        ]
                    }
                }
            }
        }

        accountant = Accountant(Journal(), config, '1')

        apply(SalaryEvent('1', 20000, datetime(2022, 4, 21), datetime(2022, 4, 21)), accountant)
        self.assertEqual(accountant.ledger.get_account_balance('SALARY'), 20000)
        self.assertEqual(accountant.ledger.get_account_balance('SAVINGS_BANK'), 20000)
        self.assertEqual(accountant.journal.entries[0].narration, 'Salary')

        apply(InvestMFEvent('2', 10000, datetime(2022, 4, 22), datetime(2022, 4, 22)), accountant)
        self.assertEqual(accountant.ledger.get_account_balance('MUTUAL_FUNDS'), 10000)
        self.assertEqual(accountant.ledger.get_account_balance('SAVINGS_BANK'), 10000)
        self.assertEqual(accountant.journal.entries[2].narration, '')

        apply(LendEvent('3', 3000, '2022-6-21', datetime(2022, 4, 23), datetime(2022, 4, 23)), accountant)
        self.assertEqual(accountant.ledger.get_account_balance('LOANS'), 3000)
        self.assertEqual(accountant.ledger.get_account_balance('RISKY_LOANS'), 0)

        apply(LendEvent('4', 2000, '2022-6-21', datetime(2022, 4, 24), datetime(2022, 4, 24), risky=True), accountant)
        self.assertEqual(accountant.ledger.get_account_balance('LOANS'), 3000)
        self.assertEqual(accountant.ledger.get_account_balance('RISKY_LOANS'), 2000)

        apply(FreelancingSalaryEvent('5', 10000, datetime(2022, 4, 25), datetime(2022, 4, 25)), accountant)
        self.assertEqual(accountant.ledger.get_account_balance('CHARITY'), 100)
        self.assertEqual(accountant.ledger.get_account_balance('SAVINGS_BANK'), 14900)
        charity_entries = [je for je in accountant.journal.entries if je.account == 'CHARITY']
        self.assertEqual(charity_entries[0].narration, 'Give charity to TATA Trusts on 10/05/2022')

    def test_list_shorthand_mixed_with_dict_and_none_narration(self):
        config = {
            'account_types': personal_fin_config['account_types'],
            'accounts': personal_fin_config['accounts'],
            'rules': {},
            'actions_config': {
                'on_event': {
                    'LendEvent': {
                        'actions': [
                            ['LOANS', 'SAVINGS_BANK', 'amount', None, {'type': '!', 'a': 'risky'}],
                            {
                                'iff': 'risky',
                                'dr_account': 'RISKY_LOANS',
                                'cr_account': 'SAVINGS_BANK',
                                'amount': 'amount',
                                'narration': 'Risky lend',
                                'meta': {'due_date': 'due_date'}
                            }
                        ]
                    }
                }
            }
        }

        accountant = Accountant(Journal(), config, '1')
        apply(LendEvent('1', 5000, '2022-6-21', datetime(2022, 4, 21), datetime(2022, 4, 21)), accountant)
        self.assertEqual(accountant.ledger.get_account_balance('LOANS'), 5000)
        self.assertEqual(accountant.journal.entries[0].narration, '')

        apply(LendEvent('2', 4000, '2022-6-21', datetime(2022, 4, 22), datetime(2022, 4, 22), risky=True), accountant)
        self.assertEqual(accountant.ledger.get_account_balance('RISKY_LOANS'), 4000)
        self.assertEqual(accountant.journal.entries[2].narration, 'Risky lend ##{"due_date": "2022-6-21"}##')

    def test_list_shorthand_validation(self):
        self.assertEqual(
            _normalize_action(['SAVINGS_BANK', 'SALARY', 'amount', 'Salary']),
            {
                'type': 'je',
                'dr_account': 'SAVINGS_BANK',
                'cr_account': 'SALARY',
                'amount': 'amount',
                'narration': 'Salary'
            }
        )
        self.assertEqual(
            _normalize_action(['SAVINGS_BANK', 'SALARY', 'amount', 'Salary', 'is_valid']),
            {
                'type': 'je',
                'dr_account': 'SAVINGS_BANK',
                'cr_account': 'SALARY',
                'amount': 'amount',
                'narration': 'Salary',
                'iff': 'is_valid'
            }
        )

        base_config = {
            'account_types': personal_fin_config['account_types'],
            'accounts': personal_fin_config['accounts'],
            'rules': {},
        }
        event = SalaryEvent('1', 1000, datetime(2022, 4, 21), datetime(2022, 4, 21))

        for bad_action in [
            ['SAVINGS_BANK', 'SALARY'],
            ['SAVINGS_BANK', 'SALARY', 'amount', 'Salary', None, 'extra']
        ]:
            config = {
                **base_config,
                'actions_config': {'on_event': {'SalaryEvent': {'actions': [bad_action]}}}
            }
            accountant = Accountant(Journal(), config, '1')
            with self.assertRaises(ValueError):
                apply(event, accountant)

        config = {
            **base_config,
            'actions_config': {'on_event': {'SalaryEvent': {'actions': ['invalid']}}}
        }
        accountant = Accountant(Journal(), config, '1')
        with self.assertRaises(TypeError):
            apply(event, accountant)
