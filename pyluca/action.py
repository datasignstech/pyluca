import json
import re
from typing import Any, Union
from pyluca.accountant import Accountant
from pyluca.event import Event
from pyluca.expression import UnsafeExpressionError, safe_eval

_OPERATOR_CONFIG = {
    '*': lambda a, b: a * b,
    '+': lambda a, b: a + b,
    '-': lambda a, b: a - b,
    '/': lambda a, b: a / b,
    'min': lambda a, b: min(a, b),
    'max': lambda a, b: max(a, b),
    '==': lambda a, b: a == b,
    '!=': lambda a, b: a != b,
    '!': lambda a, b: not a,
    '>': lambda a, b: a > b,
    '<': lambda a, b: a < b,
    '>=': lambda a, b: a >= b,
    '<=': lambda a, b: a <= b,
    'and': lambda a, b: a and b,
    'or': lambda a, b: a or b
}


# TODO: Add a config-load-time validator (e.g. validate_actions_config) to run static
# AST/safety checks on all action expressions upfront instead of failing only at runtime.
def _eval_expression(expr: str, event: Event, accountant: Accountant, context: dict) -> Any:
    def _get_event_attr(name: str) -> Any:
        if name.startswith('_') or '__' in name:
            raise UnsafeExpressionError(f'Access to private event attribute {name!r} is not allowed')
        if hasattr(event, name):
            value = getattr(event, name)
            if callable(value):
                raise UnsafeExpressionError(f'Access to callable event attribute {name!r} is not allowed')
            return value
        raise NotImplementedError(f'param {name} not implemented')

    def _get_balance(account: str) -> float:
        return accountant.ledger.get_account_balance(account)

    def _get_context(key: str) -> Any:
        return _get_param(context[key], event, accountant, context)

    return safe_eval(
        expr,
        name_resolver=_get_event_attr,
        namespaces={'event': _get_event_attr, 'balance': _get_balance, 'context': _get_context},
    )


def _apply_operator(operator: dict, event: Event, accountant: Accountant, context: dict):
    return _OPERATOR_CONFIG[operator['type']](
        _get_param(operator['a'], event, accountant, context),
        _get_param(operator.get('b'), event, accountant, context)
    )


def _get_param(
        key: Union[str, int, float, dict, None],
        event: Event,
        accountant: Accountant,
        context: dict
):
    if key is None:
        return None
    if isinstance(key, (int, float)):
        return key
    if isinstance(key, dict) and key.get('type'):
        return _apply_operator(key, event, accountant, context)
    if isinstance(key, str):
        if key.startswith('str.'):
            return key[4:]
        # TODO: Remove these legacy context./balance. exact-match shortcuts once configs migrate to
        # expression syntax (e.g. balance['SAVINGS-BANK']) for non-identifier account/context keys.
        if key.startswith('context.') and key[8:] in context:
            return _get_param(context[key[8:]], event, accountant, context)
        if key.startswith('balance.') and key[8:] in accountant.config.get('accounts', {}):
            return accountant.ledger.get_account_balance(key[8:])
        return _eval_expression(key, event, accountant, context)
    raise NotImplementedError(f'param {key} not implemented')


def _parse_narration(narration: str, event: Event, accountant: Accountant, context: dict):
    return re.sub(
        r'\{([^}]+)\}',
        lambda match: str(_get_param(match.group(1), event, accountant, context)),
        narration
    )


def _get_narration(action: dict, event: Event, accountant: Accountant, context: dict):
    narration = _parse_narration(action['narration'], event, accountant, context)
    if action.get('meta'):
        meta = {k: _get_param(v, event, accountant, context) for k, v in action['meta'].items()}
        narration = f'{narration} ##{json.dumps(meta)}##'
    return narration


def _normalize_action(action: Union[dict, list]) -> dict:
    if isinstance(action, dict):
        return action
    if isinstance(action, list):
        if len(action) < 3 or len(action) > 5:
            raise ValueError(
                'Action list shorthand must have 3 to 5 elements: '
                '[dr_account, cr_account, amount, narration, iff]'
            )
        normalized = {
            'type': 'je',
            'dr_account': action[0],
            'cr_account': action[1],
            'amount': action[2],
            'narration': action[3] if len(action) > 3 and action[3] is not None else '',
        }
        if len(action) > 4 and action[4] is not None:
            normalized['iff'] = action[4]
        return normalized
    raise TypeError(f'Action must be a dict or list, got {type(action).__name__}')


def _apply_action(
        action: Union[dict, list],
        event: Event,
        accountant: Accountant,
        context: dict,
        common_actions: dict,
        external_actions: dict
):
    action = _normalize_action(action)
    if action.get('iff') is not None and not _get_param(action['iff'], event, accountant, context):
        return
    action_type = action.get('type', 'je')
    if action_type == 'je':
        accountant.enter_journal(
            action['dr_account'],
            action['cr_account'],
            _get_param(action['amount'], event, accountant, context),
            event.date,
            _get_narration(action, event, accountant, context),
            event.event_id
        )
    elif action_type.startswith('action.'):
        for sub_action in common_actions[action_type.replace('action.', '')]['actions']:
            _apply_action(
                sub_action, event, accountant,
                {**context, **action.get('context', {})},
                common_actions,
                external_actions
            )
    elif action_type.startswith('external_action.'):
        kwargs = {k: _get_param(v, event, accountant, context) for k, v in action.get('context', {}).items()}
        external_actions[action_type.replace('external_action.', '')](**kwargs)
    else:
        raise NotImplementedError(f'"{action_type}" is not a valid action type!')


def apply(event: Event, accountant: Accountant, context: dict = None, external_actions: dict = None):
    context = context if context else {}
    event_config = accountant.config['actions_config']['on_event'][event.__class__.__name__]
    common_actions = accountant.config['actions_config'].get('common_actions', {})
    external_actions = external_actions if external_actions else {}
    for action in event_config['actions']:
        _apply_action(action, event, accountant, context, common_actions, external_actions)
