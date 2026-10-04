"""Translate approved immutable plans to shared tracker contracts; never infer levels."""
from market_contracts.trades import TrackedSetup


def tracked_setup(decision):
    if (decision.get('decision') not in {'ALERT_CE', 'ALERT_PE'}
            or decision.get('mode') not in {'PAPER', 'ALERT'}
            or (decision.get('risk') or {}).get('status') != 'ALLOWED'):
        raise ValueError('Trade handoff requires an approved entry')
    plan = decision.get('trade_setup') or {}
    fields = {key: plan[key] for key in TrackedSetup.model_fields if key in plan}
    fields.update(decision_id=decision['decision_id'], mode=decision['mode'])
    for target, source in (('entry', 'trigger_premium'), ('stop', 'option_stop'), ('triggered_at', 'trigger_timestamp')):
        if target not in fields and source in plan:
            fields[target] = plan[source]
    if 'forecast_id' not in fields and decision.get('forecast_id'):
        fields['forecast_id'] = decision['forecast_id']
    result = TrackedSetup.model_validate(fields)
    expected_side = 'CE' if decision['decision'] == 'ALERT_CE' else 'PE'
    if result.underlying != decision['instrument'] or result.option_type != expected_side:
        raise ValueError('Contract does not match approved underlying/direction')
    return result
