"""Explicit release readiness. Operational tests are not strategy validation."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from orchestrator.session import MarketSessionEngine, MarketSession

ROOT = Path(__file__).resolve().parents[1]


def sample_availability(now=None, session_engine=None):
    now = now or datetime.now(timezone.utc)
    engine = session_engine or MarketSessionEngine()
    session = engine.current_session(now)
    allowed = session in {MarketSession.CLOSED, MarketSession.HOLIDAY, MarketSession.POST_MARKET}
    return {'enabled': allowed, 'market_session': session.value, 'as_of': now.isoformat(),
        'reason': 'OFF_MARKET_UI_TEST_ONLY' if allowed else 'UI_SAMPLE_DISABLED_DURING_MARKET_OR_UNCERTAIN_SESSION',
        'mode': 'SIMULATED', 'writes_live_history': False, 'sends_telegram': False}


def configuration_version(config_dir=None):
    directory = Path(config_dir or ROOT/'config')
    digest = sha256()
    for name in ('instruments.yaml', 'indicators.yaml', 'risk.yaml', 'market_calendar.json'):
        path = directory/name
        digest.update(name.encode())
        digest.update(path.read_bytes() if path.is_file() else b'MISSING')
    return digest.hexdigest()


def strategy_validation(config_dir=None):
    directory = Path(config_dir or ROOT/'config')
    policy = directory/'release_approval.json'
    version = configuration_version(directory)
    try:
        approval = json.loads(policy.read_text(encoding='utf-8'))
        report_path = directory / approval['report_file']
        if report_path.resolve().parent != directory.resolve():
            raise ValueError('Validation report must be in configuration directory')
        raw = report_path.read_bytes()
        report = json.loads(raw)
        minimum = approval.get('minimum_sample_size')
        valid = (approval.get('status') == 'APPROVED'
            and sha256(raw).hexdigest() == approval.get('report_sha256')
            and report.get('configuration_version') == version
            and report.get('algorithm_version') == 'pipeline-v1'
            and report.get('data_mode') in {'HISTORICAL_LIVE', 'LIVE'}
            and report.get('no_lookahead_verified') is True
            and report.get('independent_out_of_sample') is True
            and report.get('option_quotes_available') is True
            and report.get('slippage_and_costs_included') is True
            and isinstance(minimum, int) and not isinstance(minimum, bool) and minimum > 0
            and isinstance(report.get('sample_size'), int) and not isinstance(report.get('sample_size'), bool) and report['sample_size'] >= minimum
            and bool(approval.get('reviewed_by')))
        return {'passed': valid, 'code': 'STRATEGY_VALIDATED' if valid else 'STRATEGY_APPROVAL_INVALID_OR_CONFIG_CHANGED',
                'configuration_version': version}
    except (OSError, ValueError, KeyError, TypeError):
        return {'passed': False, 'code': 'STRATEGY_VALIDATION_REPORT_MISSING', 'configuration_version': version}


def release_status(settings, repo, now=None):
    now = now or datetime.now(timezone.utc)
    validation = strategy_validation(settings.config_dir)
    latest = repo.latest_decision() or {}
    evidence = repo.decision_evidence(latest.get('decision_id', '')) or {}
    analysis = evidence.get('analysis') or {}
    plan = latest.get('trade_setup') or {}
    try:
        age = (now - datetime.fromisoformat(latest.get('created_at', ''))).total_seconds()
        fresh = 0 <= age <= settings.freshness_seconds
    except (ValueError, TypeError):
        fresh = False
    gates = [
        {'code': validation['code'], 'passed': validation['passed'], 'detail': 'Reviewed historical option outcomes, independent validation and matching configuration are required.'},
        {'code': 'LIVE_PROVIDER_AGREEMENT', 'passed': fresh and bool(evidence.get('provider_agreement')),
         'detail': 'Latest decision must contain independent fresh live provider evidence.'},
        {'code': 'COMPLETE_APPROVED_PLAN', 'passed': bool(plan) and latest.get('risk', {}).get('status') == 'ALLOWED',
         'detail': 'Verified contract, premium, spread, stop, targets, expiry and risk approval.'},
        {'code': 'IMMUTABLE_TRIGGER_CANDLES', 'passed': bool((analysis.get('underlying_candles') or {}).get('5m')),
         'detail': 'Chart rendering must use frozen decision-time candles.'},
        {'code': 'EXCHANGE_CALENDAR', 'passed': MarketSessionEngine().calendar_verified(now.astimezone(ZoneInfo('Asia/Kolkata')).date()),
         'detail': 'Versioned exchange calendar; uncertain special sessions remain blocked.'},
    ]
    # T-225 Batch 3: only with risk.yaml backtest_gate.mode enforce (None otherwise: the gate set is unchanged).
    from orchestrator.ideas.backtest_gate import pipeline_release_gate
    backtest = pipeline_release_gate(settings.config_dir, latest)
    if backtest is not None:
        gates.append(backtest)
    calendar_ready = next(g['passed'] for g in gates if g['code'] == 'EXCHANGE_CALENDAR')
    observation_enabled = settings.trading_mode == 'SHADOW' and calendar_ready
    return {'status': 'READY' if all(g['passed'] for g in gates) else 'BLOCKED', 'gates': gates,
        'observation': {'status': 'ENABLED' if observation_enabled else 'BLOCKED',
            'mode': settings.trading_mode, 'market_data_verified': False,
            'detail': 'SHADOW monitoring can run while alert release is blocked. Verify broker quotes, candles and independent provider freshness at market open; this status does not approve an entry or notification.'},
        'configuration_version': validation['configuration_version'], 'mode': settings.trading_mode,
        'sample': sample_availability(now), 'as_of': now.isoformat(),
        'warning': 'UI tests and operational regression counts do not establish trading accuracy.'}
