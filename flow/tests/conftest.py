def pytest_addoption(parser):
    parser.addoption("--update", action="store_true", default=False,
                     help="rewrite the golden files of tests/golden/flowir from the current converters")
