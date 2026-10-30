from replay_lab.splits import embargoed_split, walk_forward


def _days(count):
    return [f"2026-10-{day:02d}" for day in range(1, count + 1)]


def test_embargoed_split_keeps_calibration_and_gap_out_of_holdout():
    days = _days(12)
    result = embargoed_split(days, holdout_fraction=0.25, calibration=[days[3]], embargo=2)

    assert result["development"] == days[:3] + days[4:7]     # T-2349: the calibration session is in neither set
    assert result["embargo"] == days[7:9]
    assert result["holdout"] == days[9:]
    assert days[3] not in result["development"] + result["embargo"] + result["holdout"]
    assert not set(result["development"]) & set(result["embargo"] + result["holdout"])


def test_embargoed_split_drops_a_late_calibration_session_and_keeps_the_holdout():
    days = _days(12)
    result = embargoed_split(days, holdout_fraction=0.25, calibration=[days[-2]], embargo=2)

    # T-2349: 11 sessions without the calibration day -> the latest ceil(11 x 0.25) = 3 are holdout, 2 gap before
    assert result["holdout"] == [days[8], days[9], days[11]]
    assert result["embargo"] == days[6:8]
    assert result["development"] == days[:6]


def test_walk_forward_purges_label_horizon_between_train_and_test():
    days = _days(20)
    horizon_sessions = 2
    folds = walk_forward(days, min_train=5, step=2, exclude_holdout=False, embargo=horizon_sessions)
    index = {session: position for position, session in enumerate(days)}

    assert folds
    for train, test in folds:
        assert train and test
        last_train = index[train[-1]]
        first_test = index[test[0]]
        assert first_test - last_train > horizon_sessions - 1
        train_label_sessions = set(days[last_train:last_train + horizon_sessions])
        assert not train_label_sessions.intersection(test)
