import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import pic4  # noqa: E402


def test_pic4_roundtrip():
    pic4._selftest()


if __name__ == '__main__':
    test_pic4_roundtrip()
