import plumb


def test_version():
    assert plumb.__version__.count(".") == 2
