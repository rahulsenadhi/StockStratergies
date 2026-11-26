from core.fundamentals_quality import compare_value


def test_units_threshold_zero_and_basis():
    assert compare_value(10, 100000000, same_basis=True)['difference_pct'] == 0
    assert compare_value(11, 100000000, same_basis=True)['over_5_percent']
    assert compare_value(0, 0, same_basis=True)['absolute_difference_rupees'] == 0
    assert compare_value(1, 0, same_basis=True)['difference_pct'] is None
    assert compare_value(1, 10000000, same_basis=False)['status'] == 'incomparable'
