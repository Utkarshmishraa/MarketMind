"""Suite-wide test setup for every MIA package: the test-process service token (T-1190, see the module)."""
import market_observability.tests.service_token_setup  # noqa: F401  (sets the token file and TestClient's header)


def pytest_configure(config):
    # T-1709: wall-clock-sensitive test files carry `pytestmark = pytest.mark.timing`; the release gate finds them with
    # tests/ops/architecture/source_scan.py and runs them in its serial phase (tests/ops/test_t1709_timing_marker.py)
    config.addinivalue_line("markers", "timing: asserts wall-clock time; the release gate runs the file in its serial phase")
